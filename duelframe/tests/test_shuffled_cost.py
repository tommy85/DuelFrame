"""Distinct monster returns preserve every publicly recovered hand copy."""
from collections import Counter
from contextlib import nullcontext
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from duelframe.shadow import piles
from duelframe.shadow.base import DECK, EXTRA, GRAVE, HAND, MONSTER, OUT
from duelframe.shadow.ledger import Ledger
from duelframe.shadow.shadow import Shadow


def slot(zone,index=0,up=True):
    return zone<<1 | index<<6 | int(up)<<14


class UnresolvedHand(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.me,s.him,s.cursor,s.next = 1,0,6,2
        s.public = SimpleNamespace(activating=None,resolving=None,chain=[],locked=[])
        s.want = [["HandShuffle",0,0,0,0],["CardMove",5<<16,90,14,0],["CardSet",0,7,0,0],
                  ["CardMove",2<<16,90,16388,71],["RunSummon",16388,0,0,71],["CutinSuccess",0,0,0,71],
                  ["CardHappen",16388,71,11<<16,71],["ChainSet",0,2,1,71]]
        s.uids = [0,4,0,6,6,6]
        book = s.book = Ledger(lambda *args:True)
        origin = [book.new(None) for _ in range(3)]
        book.name[origin[0]] = 72
        self.stays = book.mix(0,origin)
        book.about = [0,self.stays[1],0,self.stays[2],self.stays[2],0,0,0]
        book.kind[self.stays[1]] = "b"
        s.owner = {1:2,2:4,3:6}.get
        s.way = {2:1,4:2,6:3}.get
        s.uid = lambda p,z,i:{HAND:2,7:4,2:6}[z]
        s.pile = lambda p,z:[2] if z==HAND else []
        s.free = lambda u:u==4
        s.real = lambda u:book.label(s.way(u))
        s.card = lambda u:71 if u==6 else self.fail("a concealed name is not a receipt")
        s.excluded = set()
        s.e = Mock(side_effect=lambda op,*a:dict(DuelWhichTurnNow=0,DuelGetCurrentPhase=2,
            DuelGetTurnNum=3,DuelGetCardNum=1,DuelGetCardFace=int(len(a)>1 and a[1]==2)).get(op,0))
        def question(end,number):
            counts = [[0]*18,[0]*18]
            counts[0][HAND] = number
            board = dict(my_player=1,turn_player=0,turn=3,phase=2,counts=counts,cards=[])
            return dict(end=end,said=[dict(frame=dict(board=board),facts=dict(hand=[]))])
        s.asked = [question(1,3),question(3,2),question(8,1)]
        q = s.asked[2]
        q["ask"] = ["RunDialog",4,1,3]
        packet = q["said"][0]
        packet["facts"].update(ask=q["ask"],log=s.want[3:],log_at=3,locked=[],activating=None,
            resolving=None,chain=[dict(player=0,zone=2,number=1,card=71,effect=11,state=0,now=[0,2,0],targets=[])])
        board = packet["frame"]["board"]
        board["counts"][0][7] = board["counts"][0][2] = 1
        board["cards"] = [dict(player=0,locate=7,index=0,face_up=False,card_id=0),
                          dict(player=0,locate=2,index=0,face_up=True,card_id=71)]

    def test_interchangeable_before_the_trigger_but_no_permanent_name_or_swap(self):
        s = self.s
        self.assertEqual(piles.ambiguous_last_hand(s,5),2)
        self.assertEqual(piles.ambiguous_last_hand(s,6),2)
        self.assertEqual(s.book.swaps,0)
        self.assertEqual((s.real(2),s.real(4)),(72,0))
        s.book.name[self.stays[0]] = 72
        self.assertFalse(piles.ambiguous_last_hand(s,6))

    def test_unresolved_hand_never_replaces_the_existing_deck_options(self):
        s = self.s
        s.pile = lambda p,z:{HAND:[2],DECK:[8,10]}.get(z,[])
        s.free = lambda u:u in (4,8,10)
        s.excluded.add((6,10))
        s.force = SimpleNamespace(wild=SimpleNamespace(value=0),unknown=frozenset())
        s.eligibility_at(6,True)
        self.assertEqual(s.force.unknown,frozenset((2,8)))
        prior = s.book.ways[2][0]
        s.book.kind[prior] = "b"
        s.eligibility_at(6,True)
        self.assertEqual(s.force.unknown,frozenset((8,)))
        s.book.kind[prior] = None
        s.book.never[prior].add(72)
        s.eligibility_at(6,True)
        self.assertEqual(s.force.unknown,frozenset((8,)))
        s.book.never[prior].clear()
        with patch.dict(s.book.confirmed_names,{prior:72}):
            s.eligibility_at(6,True)
            self.assertEqual(s.force.unknown,frozenset((8,)))
        s.eligibility_at(6,True)
        self.assertEqual(s.force.unknown,frozenset((2,8)))

    def test_no_eligibility_from_a_different_stay_or_an_old_menu(self):
        s = self.s
        for n,k in ((0,1),(1,2),(1,3),(2,2),(3,2),(3,3),(4,4),(5,4),(6,1),(7,3)):
            s.want[n][k] ^= 1
            self.assertFalse(piles.ambiguous_last_hand(s,6),(n,k))
            s.want[n][k] ^= 1
        for prior in s.asked:
            with patch.dict(prior["said"][0]["facts"],hand=[[0,72]]):
                self.assertFalse(piles.ambiguous_last_hand(s,6))
        for u in (2,4):
            s.excluded = {(6,u)}
            self.assertFalse(piles.ambiguous_last_hand(s,6))


class Payment(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.me,s.him,s.cursor,s.next = 1,0,4,1
        s.stay,s.stats,s.excluded,s.held = {},Counter(),set(),set()
        s.public = SimpleNamespace(said=dict(text=78,mix=[]),activating=None,locked=[],resolving=None,chain=[])
        self.hand = [2,4,6,8]
        self.grave = [10,12,14,16]
        self.names = {2:MONSTER,4:71,6:81,8:81,10:91,12:95,14:73,16:72}
        s.pile = lambda p,z: {GRAVE:self.grave,HAND:self.hand}[z]
        s.card,s.first = self.names.get,lambda x:x
        s.real = lambda u:0 if u == 2 else s.card(u)
        s.loose = lambda u:u == 2
        s.e = Mock(side_effect=lambda fn,*a: {"DuelGetTurnNum":3,"DuelWhichTurnNow":0,
                    "DuelGetCurrentPhase":2,"DuelGetHandCardOpen":0}.get(fn,
                    {DECK:20,EXTRA:12,HAND:4,GRAVE:4}.get(a[-1],0) if a else 0))
        s.seat = SimpleNamespace(stays={10:(1,0,GRAVE,91),14:(3,0,GRAVE,73),16:(4,0,GRAVE,72)})
        s.arrivals = SimpleNamespace(by_row={1:(8,0,OUT,81),9:s.seat.stays[16],
                                             10:s.seat.stays[14],13:s.seat.stays[10]})
        s.want = [["ChainStep",0,2,0,72],
                  ["CardMove",0,slot(OUT),slot(HAND,2,False),81],["CardLockon",0,525,2,81],
                  ["HandShuffle",0,0,0,0],["CardLockon",0,525,1,0],
                  ["CardLockon",0,784,1,0],["CardLockon",0,784,1,0],["CardLockon",0,269,1,0],
                  ["CardMove",0,slot(HAND,2),slot(DECK,up=False),0],
                  ["CardMove",0,slot(GRAVE,3),slot(DECK,up=False),72],
                  ["CardMove",0,slot(GRAVE,2),slot(DECK,up=False),73],
                  ["CardMove",0,slot(HAND,1),slot(DECK,up=False),0],
                  ["DeckShuffle",0,0,0,0],["CardMove",3<<16,slot(GRAVE),slot(3),91],
                  ["RunSpSummon",slot(3),0,0,91],["CutinSuccess",0,0,5,91]]
        s.uids = [0,6,6]+[0]*13
        s.waiting = s.e.waiting = ("RunList",0,39,0,0)
        self.menu = [[MONSTER,2,HAND],[71,4,HAND],[73,14,GRAVE],[72,16,GRAVE]]
        s.e.list.return_value = dict(min=1,max=1,multi=0,items=self.menu)
        s.stack = [SimpleNamespace(cursor=4,next=1,n=1,waiting=("WaitInput",2,0,2,0),
                                   ways=[[("DuelComDoCommand",0,GRAVE,1,2)]])]
        book = s.book = Ledger(lambda *args:True)
        original = [book.new(None) for _ in self.hand]
        for t,u in zip(original,self.hand):
            book.name[t] = s.real(u)
        self.stays = book.mix(3,original)
        self.old,self.free = book.of[original[2]],book.of[original[0]]
        book.about = [0]*len(s.want)
        book.about[1] = book.about[2] = original[2]
        book.about[4] = book.about[8] = self.stays[2]
        book.about[7] = book.about[11] = self.stays[1]
        s.here = {book.of[t]:u for t,u in zip(original,self.hand)}
        def exchange(p,z,i,j):
            self.assertEqual((p,z),(0,HAND))
            self.hand[i],self.hand[j] = self.hand[j],self.hand[i]
        s.exchange = exchange
        ask = ["RunDialog",4,1,3]
        self.facts = dict(hand=[],chain=[],locked=[],activating=None,resolving=None,
                          ask=ask,pile_refs=[[9,4],[10,3],[13,1]])
        counts = [[0]*18 for _ in range(2)]
        counts[0][3],counts[0][GRAVE],counts[0][HAND],counts[0][DECK],counts[0][EXTRA] = 1,1,2,24,12
        self.board = dict(my_player=1,turn=3,turn_player=0,phase=2,counts=counts,cards=[
                         dict(player=0,locate=z,index=0,card_id=code,face_up=True) for z,code in ((3,91),(GRAVE,95))])
        packet = dict(frame=dict(board=self.board,window="RunDialog",subtype=4),facts=self.facts)
        prior = dict(facts=dict(hand=[]),frame=dict(board=dict(my_player=1,counts=[[0]*18 for _ in (0,1)],cards=[])))
        prior["frame"]["board"]["counts"][0][HAND] = len(self.hand)
        s.asked = [dict(end=4,said=[prior],lies=[(0,HAND,i,t) for i,t in enumerate(self.stays)]),
                   dict(ask=ask,end=16,said=[packet])]
        catalog = patch.multiple(piles,
                      CARD_TYPES={71:1,72:1,73:1,81:2,91:1},SERIES={k:{60} for k in (71,72,73,91)},
                      PRINTED={91:(0x2000021,1,1,11)},EXTRA_MONSTERS=frozenset())
        catalog.start()
        self.addCleanup(catalog.stop)

    def test_the_spell_and_its_namesake_stay_in_hand_and_the_back_stays_anonymous(self):
        s = self.s
        self.assertEqual(piles.pending_material(s,4)[0],2)
        self.assertEqual(self.hand,[2,4,6,8])
        self.assertTrue(piles.bind_anonymous_material(s))
        self.assertEqual(self.hand,[6,4,2,8])
        self.assertEqual([s.owner(s.book.of[t]) for t in self.stays],self.hand)
        self.assertEqual(s.book.of[self.stays[2]],self.free)
        self.assertEqual(s.book.label(self.free),0)
        self.assertEqual(s.book.of[self.stays[0]],self.old)
        self.assertEqual(s.book.label(self.old),81)
        self.assertEqual(self.grave,[10,12,14,16])
        self.assertFalse(piles.bind_anonymous_material(s))
        self.assertEqual(s.book.swaps,1)

    def test_mixed_deck_returns_do_not_create_extra_cards_in_the_main_deck(self):
        s = self.s
        counts = self.board["counts"][0]
        with patch.object(piles,"EXTRA_MONSTERS",frozenset({72,73})):
            for j in (9,10):
                s.want[j][3] = slot(EXTRA,up=False)
            counts[DECK],counts[EXTRA] = 22,14
            self.assertEqual(piles.pending_material(s,4)[0],2)
            counts[DECK] += 1
            self.assertFalse(piles.pending_material(s,4))
            counts[DECK] -= 1
            counts[EXTRA] -= 1
            self.assertFalse(piles.pending_material(s,4))
            s.want[10][3] = slot(DECK,up=False)
            counts[DECK] += 1
            self.assertFalse(piles.pending_material(s,4))
            self.assertEqual((s.book.swaps,self.hand),(0,[2,4,6,8]))

    def test_surplus_menu_requires_the_actual_prefix_and_keeps_the_unused_visit(self):
        s = self.s
        s.want[4],s.want[5] = s.want[5],s.want[4]
        s.want[8],s.want[9] = s.want[9],s.want[8]
        s.arrivals.by_row[8] = s.arrivals.by_row.pop(9)
        self.facts["pile_refs"][0][0] = 8
        for i in (4,8):
            s.book.about[i],s.book.about[i+1] = s.book.about[i+1],s.book.about[i]
        s.seat.stays[12] = (2,0,GRAVE,95)
        self.menu.append([95,12,GRAVE])
        s.way = {u:w for w,u in s.here.items()}.get
        s.uid = lambda p,z,i:s.pile(p,z)[i]
        self.names[8] = s.book.name[s.book.ways[s.way(8)][0]] = 74
        self.menu.append([74,8,HAND])
        menu = s.e.list.return_value
        rest = dict(menu,items=[x for x in self.menu if x[1]!=16])
        def next_payment(e,calls,seen):
            self.assertEqual(calls[-1],("DuelListSetIndex",3))
            seen.append(("RunList",0,39,0))
            return seen[0]
        with patch.object(piles.d,"aside",return_value=nullcontext()),patch.object(piles.d,"after",side_effect=next_payment):
            for index in (0,2,3):
                with patch.dict(s.asked[0]["said"][0]["facts"],hand=[[index,81]]):
                    self.assertFalse(piles.bind_anonymous_material(s))
            with patch.dict(s.book.excluded,{self.stays[0]:{s.book.ways[s.way(8)][0]}}):
                self.assertFalse(piles.bind_anonymous_material(s))
            with patch.dict(s.book.confirmed_names,{s.book.ways[self.free][0]:74}):
                self.assertFalse(piles.bind_anonymous_material(s))
            s.held.add(8)
            self.assertFalse(piles.bind_anonymous_material(s))
            s.held.clear()
            self.assertEqual(s.book.swaps,0)
            s.e.list.side_effect = [menu,dict(rest,items=rest["items"][1:])]
            self.assertFalse(piles.bind_anonymous_material(s))
            self.assertEqual(s.book.swaps,0)
            s.e.list.side_effect = [menu,rest]
            self.assertTrue(piles.bind_anonymous_material(s))
        self.assertEqual(self.hand,[6,4,2,8])
        self.assertFalse(s.real(2))
        self.assertEqual(s.book.label(self.free),0)
        self.assertEqual(s.book.label(s.way(8)),74)
        self.assertEqual(s.seat.stays[12],(2,0,GRAVE,95))

    def deferred(self):
        s = self.hand_summon()
        self.names[4] = 81
        s.real = lambda u:0 if u==2 else s.card(u)
        s.loose = lambda u:u==2
        s.book.name[self.stays[1]] = 81
        s.want[:4] = [["CardMove",11<<16,30,218,0],["CardLockon",0,781,2,71],
                      ["DeckShuffle",0,0,0,0],["ChainEnd",0,8,1,75],["HandShuffle",0,0,0,0]]
        s.want.extend([["CardMove",4<<16,90,slot(9),81],["CardHappen",slot(9),81,11<<16,81]])
        s.uids = [8,8]+[0]*13
        s.cursor,s.asked[0]["end"],s.asked[1]["end"] = 5,0,15
        s.asked[1]["ask"] = ["WaitInput",1,0,-1]
        self.facts["ask"] = s.asked[1]["ask"]
        s.asked[1]["said"][0]["frame"].update(window="WaitInput",subtype=1)
        self.board["counts"][0][HAND] = 1
        self.board["counts"][0][9] = 1
        self.board["cards"].append(dict(player=0,locate=9,index=0,card_id=81,face_up=True))
        s.stack[0].cursor = self.first_pick.cursor = 5
        s.stack.append(self.first_pick)
        s.book.shuffles[0] = 4,self.stays
        s.book.about = [0]*5+s.book.about[4:12]+[self.stays[1]]*2
        s.arrivals.by_row = {7:s.seat.stays[16]}
        s.arrivals.raised = {5:s.seat.stays[16]}
        s.whose = lambda at:8 if at==10 else 0
        self.menu.append([81,4,HAND])
        return s

    def test_a_later_public_play_keeps_its_own_copy_in_the_two_step_payment(self):
        s = self.deferred()
        self.assertEqual(piles.deferred_hand_payment(s,5)[0],2)
        self.assertEqual(self.hand,[2,4,6,8])
        self.assertTrue(piles.bind_remaining_material(s))
        self.assertEqual(self.hand,[6,4,2,8])
        self.assertEqual([s.owner(s.book.of[t]) for t in self.stays],self.hand)
        self.assertEqual(s.book.label(s.book.of[self.stays[2]]),0)
        self.assertEqual(s.owner(s.book.of[s.book.about[13]]),4)
        self.assertEqual(s.book.swaps,1)

    def test_cannot_disqualify_a_candidate_from_a_different_question(self):
        s = self.deferred()
        for i,j in ((0,1),(1,2),(1,4),(2,1),(3,3),(4,1),(5,2),(6,2),(7,3),(8,2),
                    (9,1),(10,2),(11,1),(12,4),(13,2),(13,4)):
            s.want[i][j] ^= 1
            self.assertFalse(piles.bind_remaining_material(s),(i,j))
            s.want[i][j] ^= 1
        s.asked[1]["end"] = 13
        self.assertFalse(piles.bind_remaining_material(s))
        s.asked[1]["end"] = 15
        for dest in (slot(31),slot(9,1),slot(1)):
            s.want[13][3] = s.want[14][1] = dest
            self.assertFalse(piles.bind_remaining_material(s))
        s.want[13][3] = s.want[14][1] = slot(9)
        with patch.dict(self.facts,ask=["RunDialog",4,1,3]):
            self.assertFalse(piles.bind_remaining_material(s))
        with patch.dict(self.board["cards"][-1],card_id=91):
            self.assertFalse(piles.bind_remaining_material(s))
        self.board["counts"][0][HAND] = 2
        self.assertFalse(piles.bind_remaining_material(s))
        self.board["counts"][0][HAND] = 1
        read = s.e.side_effect
        s.e.side_effect = lambda op,*a:1 if op=="DuelGetCardFace" else read(op,*a)
        self.assertFalse(piles.bind_remaining_material(s))
        s.e.side_effect = read
        s.uids[1] = 2
        self.assertFalse(piles.bind_remaining_material(s))
        self.assertEqual(self.hand,[2,4,6,8])
        self.assertFalse(s.book.swaps)

    def test_terminal_payment_cannot_use_a_namesake_as_the_later_activation(self):
        s = self.deferred()
        s.want.extend([["CardMove",12<<16,slot(9),slot(GRAVE,3),81],["DuelEnd",1,1,0,0]])
        s.book.about.extend([self.stays[1],0])
        pkt = s.asked[1]["said"][0]
        pkt["frame"].update(window="DuelEnd",subtype=0)
        s.asked[1].update(ask=["DuelEnd",1,1,0],end=17)
        self.facts["ask"] = s.asked[1]["ask"]
        self.board["counts"][0][9] = 0
        self.board["counts"][0][GRAVE] = 4
        self.board["cards"][-1].update(locate=GRAVE,index=3)
        for n in (14,15):
            s.book.about[n] = self.stays[2]
            self.assertFalse(piles.bind_remaining_material(s))
            s.book.about[n] = self.stays[1]
        self.assertTrue(piles.bind_remaining_material(s))
        self.assertEqual([s.owner(s.book.of[s.book.about[n]]) for n in (13,14,15)],[4,4,4])

    def test_incomplete_observations_or_inconsistent_history_do_not_move_a_card(self):
        s = self.s
        for entry,changes in ((piles.SERIES, {73:{50}}), (self.facts,dict(hand=[[2,81]])),
                              (self.facts,dict(pile_refs=[[9,4],[13,1]])),
                              (self.board["cards"][1],dict(card_id=96)),
                              (s.arrivals.by_row,{1:(8,0,OUT,82)}),
                              (s.here,{self.old:8}),(s.book.excluded,{self.stays[2]:{s.book.ways[self.free][0]}})):
            with patch.dict(entry,changes):
                self.assertFalse(piles.bind_anonymous_material(s),changes)
        s.excluded.add((4,2))
        self.assertFalse(piles.bind_anonymous_material(s))
        s.excluded.clear()
        s.loose = lambda u:u in (2,8)
        self.assertFalse(piles.bind_anonymous_material(s))
        self.assertFalse(s.book.swaps)
        self.assertEqual(self.hand,[2,4,6,8])

    def test_each_required_history_and_public_slot_is_bound_once(self):
        s = self.s
        for i,j in ((1,2),(1,4),(2,2),(3,1),(4,2),(7,1),(8,3),(10,4),(12,1),(13,2),(14,1),(15,3)):
            s.want[i][j] ^= 1
            self.assertFalse(piles.bind_anonymous_material(s),(i,j))
            s.want[i][j] ^= 1
        s.uids[1] = 8
        self.assertFalse(piles.bind_anonymous_material(s))
        self.assertEqual(self.hand,[2,4,6,8])

    def test_only_the_actual_first_menu_can_establish_the_anonymous_payment(self):
        s = self.s
        for items in (self.menu[:-1],self.menu+self.menu[:1],self.menu+[[81,6,HAND]],
                      [[MONSTER,2,GRAVE],*self.menu[1:]],[[81,6,HAND],*self.menu[1:]],
                      [[MONSTER,2,HAND],*self.menu[:-1]]):
            with patch.dict(s.e.list.return_value,items=items):
                self.assertFalse(piles.bind_anonymous_material(s))
        with patch.dict(s.e.list.return_value,multi=1):
            self.assertFalse(piles.bind_anonymous_material(s))
        s.stack[0].ways[0][0] = ("DuelComDoCommand",0,GRAVE,2,2)
        self.assertFalse(piles.bind_anonymous_material(s))
        self.assertEqual(s.book.swaps,0)
        self.assertEqual(self.hand,[2,4,6,8])

    def test_eligibility_is_temporary_and_never_expands_to_an_excluded_slot(self):
        s = self.s
        s.public.said = dict(text=275,mix=[])
        s.waiting = None
        s.force = SimpleNamespace(wild=SimpleNamespace(value=0),unknown=frozenset({8}))
        s.eligibility_at(4,near=True)
        self.assertEqual(s.force.unknown,frozenset({2}))
        self.assertTrue(s.force.wild.value)
        s.excluded.add((4,2))
        s.eligibility_at(4,near=True)
        self.assertFalse(s.force.wild.value)
        self.assertEqual(s.force.unknown,frozenset())
        self.assertFalse(s.book.swaps)
        self.assertEqual(self.hand,[2,4,6,8])
        s.e.list.assert_not_called()

    def hand_summon(self):
        s = self.s
        # Two unassigned backs, one previously revealed card assigned to
        # the anonymous payment, and a known caller after the payment.
        self.names[4] = MONSTER
        s.real = lambda u:0 if u in (2,4) else s.card(u)
        s.loose = lambda u:u in (2,4)
        s.book.name[s.book.ways[s.book.of[self.stays[1]]][0]] = 0
        self.names[8] = 71
        s.book.name[s.book.ways[s.book.of[self.stays[3]]][0]] = 71
        s.book.name[self.stays[3]] = 71
        s.whose = lambda n:8 if n==9 else 0
        s.book.about[4:12] = [0,self.stays[2],0,self.stays[2],0,self.stays[3],self.stays[3],0]
        s.want[4:] = [["CardLockon",0,784,1,0],["CardLockon",0,525,1,0],
                      ["CardMove",0,slot(GRAVE,3),slot(DECK,up=False),72],
                      ["CardMove",0,slot(HAND,2),slot(DECK,up=False),0],
                      ["DeckShuffle",0,0,0,0],["CardMove",3<<16,slot(HAND,2,False),slot(3),71],
                      ["RunSpSummon",slot(3),0,0,71],["CutinSuccess",0,0,0x4005,71]]
        s.arrivals.by_row = {6:s.seat.stays[16]}
        s.arrivals.raised = {4:s.seat.stays[16]}
        before = [[0]*18 for _ in range(2)]
        before[0][HAND] = len(self.hand)
        self.before = dict(my_player=1,counts=before,cards=[])
        s.asked[0]["said"] = [dict(frame=dict(board=self.before),facts=dict(hand=[]))]
        s.asked[1]["end"] = 12
        self.facts["pile_refs"] = [[6,4]]
        self.board["counts"][0][GRAVE] = 3
        self.board["counts"][0][DECK] = 22
        self.board["cards"] = [dict(player=0,locate=z,index=i,card_id=code,face_up=True)
                                for z,i,code in ((3,0,71),(GRAVE,0,91),(GRAVE,1,95),(GRAVE,2,73))]
        s.stack[0].ways = [[("DuelComDoCommand",0,HAND,3,2)]]
        self.menu[:] = [[MONSTER,2,HAND]]
        self.first_pick = SimpleNamespace(cursor=4,next=1,n=1,waiting=s.waiting,offer=[2,16],why="RunList 0 39",
                                          ways=[[("DuelDlgSetResult",1),("DuelListSetCardExData",1,1),("DuelListSetIndex",1)]])
        return s

    def test_eligibility_precedes_the_grave_pick_and_only_the_last_menu_binds(self):
        s = self.hand_summon()
        self.assertEqual(piles.pending_material(s,4)[0],2)
        self.assertFalse(piles.bind_anonymous_material(s))
        self.assertFalse(s.book.swaps)
        s.stack.append(self.first_pick)
        self.assertTrue(piles.bind_remaining_material(s))
        self.assertEqual(self.hand,[6,4,2,8])
        self.assertEqual([s.owner(s.book.of[t]) for t in self.stays],self.hand)
        self.assertEqual([s.book.label(s.book.of[t]) for t in self.stays],[81,0,0,71])
        self.assertFalse(piles.bind_remaining_material(s))
        self.assertEqual(s.book.swaps,1)

    def test_intervening_chain_can_leave_the_shuffled_hand_unchanged(self):
        s = self.hand_summon()
        gap = [["CardHappen",27,95,11<<16,95],["CardMove",1<<24,27,16417,95],
               ["ChainSet",257,HAND,1,95],["ChainRun",257,HAND,1,95],
               ["ChainStep",257,HAND,0,95],["ChainEnd",257,HAND,1,95],
               ["CardFlipTurn",16390,0,2,72]]
        n = len(gap)
        s.want[4:4] = gap
        s.book.about[4:4] = [0]*n
        s.uids[4:4] = [0]*n
        s.cursor += n
        s.next = 2
        s.asked[1]["end"] += n
        prior = dict(hand=[])
        s.asked.insert(1,dict(end=s.cursor,said=[dict(frame=dict(board=self.before),facts=prior)]))
        self.facts["pile_refs"] = [[6+n,4]]
        s.arrivals.by_row = {6+n:s.seat.stays[16]}
        s.arrivals.raised = {4+n:s.seat.stays[16]}
        s.whose = lambda i:8 if i==9+n else 0
        s.stack.append(self.first_pick)
        for point in s.stack:
            point.cursor,point.next = s.cursor,s.next
        self.assertEqual(piles.pending_material(s,s.cursor)[0],2)
        for event in (["HandShuffle",0,0,0,0],["CardMove",0,30,26,0],["CardMove",0,26,30,0],
                      ["CardLockon",0,HAND,2,81],["TurnChange",1,0,0,0],["CardHappen",26,81,0,81]):
            s.want[4] = event
            self.assertFalse(piles.pending_material(s,s.cursor))
        s.want[4] = gap[0]
        s.excluded.add((s.cursor,6))
        self.assertFalse(piles.pending_material(s,s.cursor))
        s.excluded.clear()
        with patch.dict(s.asked[0]["said"][0]["facts"],hand=[[2,81]]):
            self.assertFalse(piles.pending_material(s,s.cursor))
        with patch.dict(self.before,cards=[dict(player=0,locate=HAND,index=0,card_id=71,face_up=True)]):
            self.assertFalse(piles.pending_material(s,s.cursor))
        self.assertTrue(piles.bind_remaining_material(s))
        self.assertEqual(self.hand,[6,4,2,8])

    def test_only_a_back_with_compatible_histories_can_pay(self):
        s = self.hand_summon()
        s.stack.append(self.first_pick)
        s.excluded.add((4,2))
        self.assertEqual(piles.pending_material(s,4)[0],4)
        self.assertFalse(piles.bind_remaining_material(s))
        s.excluded.add((4,4))
        self.assertFalse(piles.pending_material(s,4))
        s.excluded.clear()
        s.book.name[self.stays[2]] = 81
        self.assertFalse(piles.pending_material(s,4))
        s.book.name[self.stays[2]] = 0
        for i,j in ((3,1),(4,2),(5,2),(6,4),(7,2),(8,1),(9,2),(10,1),(11,1)):
            s.want[i][j] ^= 1
            self.assertFalse(piles.bind_remaining_material(s),(i,j))
            s.want[i][j] ^= 1
        for table,change in ((self.facts,dict(pile_refs=[])),(self.board["cards"][1],dict(card_id=72)),
                             (s.e.list.return_value,dict(items=[[MONSTER,2,HAND],[MONSTER,4,HAND]]))):
            with patch.dict(table,change):
                self.assertFalse(piles.bind_remaining_material(s))
        for offer in ([16,2],[4,16],[2,16,6],[2,16,8],[2,16,999]):
            with patch.object(self.first_pick,"offer",offer):
                self.assertFalse(piles.bind_remaining_material(s))
        s.stack[0].ways = [[("DuelComDoCommand",0,HAND,2,2)]]
        self.assertFalse(piles.bind_remaining_material(s))
        self.assertEqual(self.hand,[2,4,6,8])
        self.assertFalse(s.book.swaps)

    def test_prior_and_final_packets_must_agree_that_no_hand_slot_is_public(self):
        s = self.hand_summon()
        s.stack.append(self.first_pick)
        for board in (self.before,self.board):
            for change in (dict(my_player=0),dict(cards=board["cards"]+[
                    dict(player=0,locate=HAND,index=0,card_id=81,face_up=True)]),
                    dict(cards=board["cards"]+[dict(player=0,locate=HAND,index=0,card_id=0,face_up=True)])):
                with patch.dict(board,change):
                    self.assertFalse(piles.bind_remaining_material(s))
        read = s.e.side_effect
        with patch.object(s.e,"side_effect",lambda fn,*a:1 if fn=="DuelGetCardFace" else read(fn,*a)):
            self.assertFalse(piles.bind_remaining_material(s))
        s.asked[0]["said"].append(dict(frame=dict(board=self.before),facts=dict(hand=[])))
        for i in (0,2):
            with patch.dict(s.asked[0]["said"][0]["facts"],hand=[[i,81]]):
                self.assertFalse(piles.bind_remaining_material(s))
        self.before["counts"][0][HAND] -= 1
        self.assertFalse(piles.bind_remaining_material(s))
        self.assertEqual(self.hand,[2,4,6,8])
        self.assertFalse(s.book.swaps)
