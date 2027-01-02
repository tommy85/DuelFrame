"""An anonymous grave highlight can have a public instance witness."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from duelframe.shadow.engine import BANISHED, DECK, GRAVE, HAND, Seat, service_frame
from duelframe.shadow.ledger import Ledger
from duelframe.shadow.piles import Arrivals, current, reveal_indices, revealed_graves
from duelframe.shadow.rules import Rules


class Game:
    top = 902
    count = 2

    @staticmethod
    def card(uid):
        return 99

    def __call__(self, name, *args):
        if name == "DuelGetCardNum" and args == (0, GRAVE):
            return self.count
        if name == "DuelGetCardUniqueID" and args == (0, GRAVE, self.count-1):
            return self.top
        raise AssertionError((name, args))


class SequentialReveals(unittest.TestCase):
    """The two presentations of a card name need not share a picture."""

    def setUp(self):
        self.ask = ("RunDialog",3,93,0,1)
        self.listing = ("RunList",1,6,0,1)
        self.mark = ["CardLockon",1,2 << 8 | GRAVE,1,0]
        self.s = SimpleNamespace(
            him=1, cursor=5, next=0, waiting=self.listing, stack=[],
            public=SimpleNamespace(resolving=1,said={"text":754,"mix":[]},
                                   chain=[dict(number=1,state=1,player=1,zone=8,card=18)]),
            want=[None]*3+[["ChainRun",257,8,1,18],["ChainStep",257,8,0,18],
                           self.mark[:],self.mark[:],["CardLockon",0,7,1,0],["ChainEnd",257,8,1,18]],
            asked=[dict(end=9)], pile=lambda p,z:[11,35,53], card=lambda u:91,
            first=lambda m:90 if m==91 else m,
            seat=SimpleNamespace(stays={11:(1,1,GRAVE,91),35:(2,1,GRAVE,91),53:(3,1,GRAVE,91)}),
            arrivals=SimpleNamespace(raised={5:(3,1,GRAVE,91),6:(2,1,GRAVE,91)}))
        self.cards = [[90,11,GRAVE],[90,35,GRAVE],[90,53,GRAVE]]

    def step(self, kind, moves, offer=None):
        self.s.stack.append(SimpleNamespace(why=kind,cursor=5,n=1,ways=[moves],offer=offer,next=0,
                                            waiting=self.ask if kind.startswith("RunDialog") else self.listing))

    def choose(self, choices, index):
        self.step("RunList 1 6",[("DuelListSetCardExData",index,1),("DuelListSetIndex",index)],choices)

    def test_match_original_stays_in_order_across_the_continue_question(self):
        s = self.s
        self.assertEqual(revealed_graves(s,self.cards),2)
        self.choose([11,35,53],2)
        s.waiting = self.ask
        self.assertEqual(revealed_graves(s),1)
        self.step("RunDialog 3 93",[("DuelDlgSetResult",1)])
        s.waiting = self.listing
        self.assertEqual(revealed_graves(s,self.cards[:2]),1)
        self.assertEqual(revealed_graves(s,self.cards[1::-1]),0)
        self.assertIsNone(revealed_graves(s,self.cards))
        self.assertIsNone(revealed_graves(s,self.cards[1:]))
        self.choose([35,11],0)
        s.waiting = self.ask
        self.assertEqual(revealed_graves(s),0)

    def test_no_choice_from_unconfirmed_slots_or_unrelated_effects(self):
        s = self.s
        for value in (None,(3,1,GRAVE,91),(2,0,GRAVE,91),(2,1,GRAVE,90)):
            with patch.dict(s.arrivals.raised,{6:value}):
                self.assertIsNone(revealed_graves(s,self.cards))
        with patch.dict(s.public.said,text=94):
            self.assertIsNone(revealed_graves(s,self.cards))
        with patch.object(s.public,"resolving",None):
            self.assertIsNone(revealed_graves(s,self.cards))
        with patch.dict(s.asked[0],end=7):
            self.assertIsNone(revealed_graves(s,self.cards))
        for k,v in ((1,0),(2,GRAVE),(3,0),(4,91)):
            s.want[6][k]=v
            self.assertIsNone(revealed_graves(s,self.cards))
            s.want[6]=self.mark[:]
        self.assertIsNone(revealed_graves(s,[self.cards[2],self.cards[2]]))
        self.assertIsNone(revealed_graves(s,[[92,35,GRAVE],self.cards[2]]))

    def test_prior_answer_and_offer_must_agree_with_the_public_prefix(self):
        s = self.s
        self.choose([11,35,53],1)
        s.waiting = self.ask
        self.assertIsNone(revealed_graves(s))
        self.step("RunDialog 3 93",[("DuelDlgSetResult",1)])
        s.waiting = self.listing
        self.assertIsNone(revealed_graves(s,self.cards[:2]))
        s.stack.clear()
        self.choose([11,35,53],2)
        self.step("RunDialog 3 93",[("DuelDlgSetResult",0)])
        self.assertIsNone(revealed_graves(s,self.cards[:2]))

    def test_first_stay_was_already_on_top_before_the_second_was_promoted(self):
        s = self.s
        s.arrivals.raised.pop(5)
        s.arrivals.entered = {3:2}
        s.want[:3] = [["Idle",0,0,0,0],["CardMove",0,31,1<<14|2<<6|GRAVE<<1|1,91],["Idle",0,0,0,0]]
        s.uids = [0,53,0,0,0]
        s.me,s.arrival_board = 0,Rules.arrival_board
        s.arrivals.movement = {1:31,2:32,3:33}
        s.seat.pile_entry = {11:31,35:32,53:33}
        marks = [[1,GRAVE,i,91,90,m]for i,m in enumerate([31,33,32])]
        board = dict(my_player=0,counts=[[0]*18 for _ in range(2)],
                     cards=[dict(player=1,locate=GRAVE,index=i,face_up=True,card_id=91)for i in range(3)])
        board["counts"][1][GRAVE] = 3
        s.asked[0]["said"] = [dict(frame=dict(board=board),facts=dict(pile_names=marks))]
        self.assertEqual(revealed_graves(s,self.cards),2)
        marks[0][5],marks[1][5] = 33,31
        self.assertIsNone(revealed_graves(s,self.cards))
        marks[0][5],marks[1][5] = 31,33
        saved = marks.pop(1)
        self.assertIsNone(revealed_graves(s,self.cards))
        marks.insert(1,saved)
        s.want.append(["CardMove",12<<16,1<<14|8<<1|1,1<<14|3<<6|GRAVE<<1|1,91])
        s.asked[0]["end"] += 1
        s.arrivals.entered[4],s.arrivals.movement[4] = len(s.want),34
        board["counts"][1][GRAVE] += 1
        board["cards"].append(dict(player=1,locate=GRAVE,index=3,face_up=True,card_id=91))
        marks[:] = [marks[1],[1,GRAVE,3,91,90,34]]
        self.assertEqual(revealed_graves(s,self.cards),2)
        for wrong in (31,35):
            marks[-1][-1] = wrong
            self.assertIsNone(revealed_graves(s,self.cards))
        marks[-1][-1] = 34
        s.arrivals.entered[4] -= 1
        self.assertIsNone(revealed_graves(s,self.cards))
        s.arrivals.entered[4] += 1
        for conflict in (["CardMove",0,31,1<<14|2<<6|GRAVE<<1|1,91],self.mark[:],
                         ["CardHappen",1<<14|2<<6|GRAVE<<1|1,91,11<<16,91]):
            s.want[2] = conflict
            self.assertIsNone(revealed_graves(s,self.cards))
        s.want[2] = ["Idle",0,0,0,0]
        s.uids[1] = 35
        self.assertIsNone(revealed_graves(s,self.cards))
        s.uids[1] = 53
        self.choose([11,35,53],2)
        s.waiting = self.ask
        self.assertEqual(revealed_graves(s),1)
        self.step("RunDialog 3 93",[("DuelDlgSetResult",1)])
        s.waiting = self.listing
        self.assertEqual(revealed_graves(s,self.cards[:2]),1)
        s.arrivals.raised.clear()
        self.assertIsNone(revealed_graves(s,self.cards[:2]))

    def observed_top(self, *, summon=False):
        s = self.s
        s.next, s.me = 1, 0
        s.uid,s.e = lambda *args:0,lambda *args:0
        s.pile = lambda p,z: [11,35,53] if z == GRAVE else []
        s.arrival_board, s.same_monster = Rules.arrival_board, Rules.same_monster
        s.uids = [53,77,77,0,0]
        # The last deposit left again. It had covered a different copy.
        s.want[:3] = [["CardMove",0,31,16545,91],["CardMove",0,31,16609,91],["CardMove",0,16609,27,91]]
        s.arrivals.raised.pop(5)
        s.arrivals.entered = {3:1,4:2}
        s.arrivals.movement = {1:31,2:32,3:33,4:34}
        s.arrivals.by_row = {2:(4,1,GRAVE,91)}
        s.seat.pile_entry = {11:31,35:32,53:33}
        if summon:
            s.waiting = ("RunList",1,9,0,1)
            s.want[7:8] = [self.mark[:],["CardMove",3<<16,16417,16387,91],["RunSpSummon",16387,0,0,91],
                           ["CutinSuccess",1,0,132,91],["DeckShuffle",1,0,0,0]]
            s.arrivals.raised[7] = (1,1,GRAVE,91)
            s.arrivals.by_row[8] = (3,1,GRAVE,91)

        def packet(seq,placed=False):
            cards = [dict(player=1,locate=GRAVE,index=i,face_up=True,card_id=91) for i in range(len(seq))]
            labels = [[1,GRAVE,i,91,90,m] for i,m in enumerate(seq)]
            counts = [[0]*18 for _ in range(2)]
            counts[1][GRAVE] = len(seq)
            if placed:
                counts[1][1] = 1
                cards.append(dict(player=1,locate=1,index=0,face_up=True,card_id=91))
            return dict(frame=dict(board=dict(my_player=0,counts=counts,cards=cards)),facts=dict(pile_names=labels))
        before = packet([31,32,33])
        after = packet([32,31],True) if summon else packet([31,33,32])
        s.asked = [dict(end=3,said=[before]),dict(end=len(s.want),said=[after])]
        return before,after

    def test_numbered_top_before_the_link_survives_the_loss_of_a_later_deposit(self):
        before,after = self.observed_top()
        s = self.s
        self.assertEqual(revealed_graves(s,self.cards),2)
        for packet,index in ((before,2),(after,1)):
            labels = packet["facts"]["pile_names"]
            labels[index][-1] = 34
            self.assertIsNone(revealed_graves(s,self.cards))
            labels[index][-1] = 33
        with patch.dict(s.asked[0],end=2):
            self.assertIsNone(revealed_graves(s,self.cards))
        s.uids[0] = 11
        self.assertIsNone(revealed_graves(s,self.cards))

    def test_original_top_summoned_after_two_grave_promotions_requires_the_matching_exit(self):
        before,after = self.observed_top(summon=True)
        s = self.s
        self.assertEqual(reveal_indices(s,self.cards,3),[2,1,0])
        with patch.dict(s.arrivals.by_row,{8:(2,1,GRAVE,91)}):
            self.assertIsNone(reveal_indices(s,self.cards,3))
        for at,key in ((8,1),(8,2),(8,3),(9,1),(10,3),(10,4)):
            s.want[at][key] ^= 1
            self.assertIsNone(reveal_indices(s,self.cards,3),(at,key))
            s.want[at][key] ^= 1
        with patch.dict(after["frame"]["board"]["cards"][-1],face_up=False):
            self.assertIsNone(reveal_indices(s,self.cards,3))
        after["facts"]["pile_names"].pop()
        self.assertIsNone(reveal_indices(s,self.cards,3))

    def test_terminal_reveal_without_labels_needs_numbered_copies_and_the_exact_exit(self):
        before,after = self.observed_top(summon=True)
        s = self.s
        del after["facts"]["pile_names"]
        self.assertIsNone(reveal_indices(s,self.cards,3))
        s.want.append(["DuelEnd",2,1,0,0])
        s.asked[-1].update(end=len(s.want),ask=s.want[-1][:4])
        self.assertEqual(reveal_indices(s,self.cards,3),[2,1,0])
        with patch.dict(s.arrivals.by_row,{8:(2,1,GRAVE,91)}):
            self.assertIsNone(reveal_indices(s,self.cards,3))
        with patch.dict(after["frame"]["board"]["cards"][0],card_id=92):
            self.assertIsNone(reveal_indices(s,self.cards,3))
        with patch.dict(after["facts"],pile_names=[]):
            self.assertIsNone(reveal_indices(s,self.cards,3))
        labels = before["facts"]["pile_names"]
        for i in range(3):
            with patch.dict(before["facts"],pile_names=labels[:i]+labels[i+1:]):
                self.assertIsNone(reveal_indices(s,self.cards,3))
        with patch.dict(before["facts"],pile_names=[labels[0][:-1]+[32],labels[1][:-1]+[31],labels[2]]):
            self.assertIsNone(reveal_indices(s,self.cards,3))
        board = after["frame"]["board"]
        s.want.insert(-1,["CardMove",0,31,16545,91])
        s.asked[-1]["end"] += 1
        board["counts"][1][GRAVE] += 1
        board["cards"].append(dict(player=1,locate=GRAVE,index=2,face_up=True,card_id=91))
        self.assertIsNone(reveal_indices(s,self.cards,3))
        s.want.pop(-2)
        s.asked[-1]["end"] -= 1
        board["counts"][1][GRAVE] -= 1
        board["cards"].pop()
        self.assertEqual(reveal_indices(s,self.cards,3),[2,1,0])
        del s.arrivals.raised[6]
        self.assertIsNone(reveal_indices(s,self.cards,3))

    def test_the_destination_must_be_empty_even_if_its_occupant_has_the_same_name(self):
        before,_ = self.observed_top(summon=True)
        s,board = self.s,before["frame"]["board"]
        for name in ("e","uid"):
            with patch.object(s,name,lambda *args:1):
                self.assertIsNone(reveal_indices(s,self.cards,3))
        board["counts"][1][1] = 1
        self.assertIsNone(reveal_indices(s,self.cards,3))
        board["counts"][1][1] = 0
        board["cards"].append(dict(player=1,locate=1,index=0,face_up=True,card_id=91))
        self.assertIsNone(reveal_indices(s,self.cards,3))

    def test_direct_deposit_cannot_override_the_observed_top_or_its_movement_number(self):
        before,_ = self.observed_top(summon=True)
        s = self.s
        s.want[:3] = [["Idle",0,0,0,0],["Idle",0,0,0,0],s.want[0]]
        s.arrivals.entered = {3:3}
        s.uids[:3] = [0,0,53]
        self.assertEqual(reveal_indices(s,self.cards,3),[2,1,0])
        with patch.dict(s.seat.pile_entry,{53:34}):
            self.assertIsNone(reveal_indices(s,self.cards,3))
        before["facts"]["pile_names"][-1][-1] = 34
        self.assertIsNone(reveal_indices(s,self.cards,3))

    def test_a_grave_choice_and_a_shown_hand_slot_can_be_sequential(self):
        s = self.s
        s.pile = lambda p,z: [11,35,53] if z == GRAVE else [7,9]
        s.want[6] = ["CardLockon",1,1 << 8 | HAND,2,91]
        del s.arrivals.raised[6]
        rows = [[90,7,HAND],[90,9,HAND],*self.cards]
        self.assertEqual(revealed_graves(s,rows),4)
        self.choose([u for _,u,_ in rows],4)
        s.waiting = self.ask
        self.assertEqual(revealed_graves(s),1)
        self.step("RunDialog 3 93",[("DuelDlgSetResult",1)])
        s.waiting = self.listing
        self.assertEqual(revealed_graves(s,rows[:-1]),1)
        s.want[6][-1] = 92
        self.assertIsNone(revealed_graves(s,rows[:-1]))

    def combined(self):
        s = self.s
        s.waiting = ("RunList",1,9,0,1)
        s.want.insert(5,["CardLockon",1,1 << 8 | HAND,2,91])
        s.asked[0]["end"] += 1
        s.arrivals.raised = {i+1:x for i,x in s.arrivals.raised.items()}
        s.pile = lambda p,z: [11,35,53] if z == GRAVE else [7,9]
        return [[90,9,HAND],self.cards[1],self.cards[2]]

    def test_hand_slot_and_two_grave_stays_are_distinct_in_one_reveal(self):
        cards = self.combined()
        self.assertEqual(reveal_indices(self.s,cards,3),[0,2,1])
        self.assertEqual(reveal_indices(self.s,cards[::-1],3),[2,0,1])
        self.assertEqual(reveal_indices(self.s,[self.cards[0],*cards],3),[1,3,2])
        self.assertIsNone(reveal_indices(self.s,cards,2))
        self.assertIsNone(reveal_indices(self.s,[cards[0],cards[1],cards[1]],3))
        self.assertIsNone(reveal_indices(self.s,[[90,7,HAND],*cards[1:]],3))
        self.assertIsNone(reveal_indices(self.s,[[90,9,GRAVE],*cards[1:]],3))

    def test_combined_reveal_requires_the_complete_public_slot_evidence(self):
        cards = self.combined()
        s = self.s
        with patch.dict(s.arrivals.raised,{7:None}):
            self.assertIsNone(reveal_indices(s,cards,3))
        with patch.object(s,"waiting",self.listing):
            self.assertIsNone(reveal_indices(s,cards,3))
        for hand in ([9,9],[35,9],[0,9],[-1,9],[True,9]):
            with patch.object(s,"pile",lambda p,z:[11,35,53] if z==GRAVE else hand):
                self.assertIsNone(reveal_indices(s,cards,3))
        for k,v in ((1,0),(2,3 << 8 | HAND),(2,DECK),(3,1),(4,0),(4,90)):
            row = s.want[5][:]
            s.want[5][k] = v
            self.assertIsNone(reveal_indices(s,cards,3))
            s.want[5] = row

    def test_a_later_selector_cannot_reuse_an_earlier_group(self):
        cards = self.combined()
        self.choose([11,35,53],2)
        self.assertIsNone(reveal_indices(self.s,cards,3))
        self.step("RunDialog 3 93",[("DuelDlgSetResult",1)])
        self.assertIsNone(reveal_indices(self.s,cards,3))
        for step in self.s.stack:
            step.cursor = 3
        self.assertEqual(reveal_indices(self.s,cards,3),[0,2,1])

    def test_only_the_current_link_and_an_uninterrupted_group_are_evidence(self):
        s = self.s
        for field,value in (("state",0),("number",2),("player",0),("card",19),("zone",7)):
            with patch.dict(s.public.chain[0],{field:value}):
                self.assertIsNone(revealed_graves(s,self.cards))
        with patch.object(s.public,"chain",s.public.chain*2):
            self.assertIsNone(revealed_graves(s,self.cards))
        with patch.object(s,"want",s.want[:-1]+[self.mark,s.want[-1]]), patch.dict(s.asked[0],end=10):
            with patch.dict(s.arrivals.raised,{8:(1,1,GRAVE,91)}):
                self.assertIsNone(revealed_graves(s,self.cards))
        with patch.dict(s.asked[0],end=8):
            self.assertIsNone(revealed_graves(s,self.cards))
        self.choose([11,35,53],2)
        self.step("RunDialog 3 93",[("DuelDlgSetResult",1)])
        for item in s.stack:
            with patch.object(item,"next",1):
                self.assertIsNone(revealed_graves(s,self.cards[:2]))
            with patch.object(item,"waiting",(*item.waiting[:3],1,1)):
                self.assertIsNone(revealed_graves(s,self.cards[:2]))
            with patch.object(item,"waiting",(*item.waiting[:4],0)):
                self.assertIsNone(revealed_graves(s,self.cards[:2]))


class GraveMarks(unittest.TestCase):
    def setUp(self):
        self.game = Game()
        self.s = Seat(self.game, SimpleNamespace(told=[], locked=[]), 1, "test")
        self.grave = GRAVE << 1 | 1 << 14
        for i, uid in enumerate((902, 904)):
            self.s.event("CardMove", uid, DECK << 1, self.grave | i << 6, None)

    def test_promotions_bind_both_copies_and_stay_local(self):
        s = self.s
        for uid in (902, 904, 904):
            self.game.top = uid
            s.event("GraveTop", 0, GRAVE, uid, None)
            s.event("CardLockon", 0, GRAVE | 256, 1, None)
        self.assertEqual(s.grave_marks, [[2,1],[3,2],[4,2]])
        self.assertEqual(s.pile_refs, [])
        self.assertEqual(s.log[2:], [["CardLockon",0,GRAVE | 256,1,0]]*3)
        with patch.object(s, "board", return_value={}):
            tail = s.terminal(1, 1)
        self.assertEqual(tail["grave_marks"], s.grave_marks)
        sent = service_frame(dict(facts=dict(log=s.log, grave_marks=s.grave_marks)))
        self.assertEqual(sent["facts"], dict(log=s.log))
        self.assertNotIn("902", repr(tail))
        self.assertNotIn("904", repr(tail))
        a = Arrivals()
        a.read(0, s.log[:2], ())
        a.read(2, s.log[2:], (), grave_marks=s.grave_marks)
        self.assertEqual(a.copy().origin(2), (1,0,GRAVE))
        self.assertIsNone(current(SimpleNamespace(arrivals=a), 2))
        book = Ledger(lambda *_: True)
        book.read(s.log, arrivals=a)
        x,y = book.about[:2]
        self.assertNotEqual(x,y)
        self.assertEqual(book.about[2:], [x,y,y])
        self.assertEqual(book.at[0,GRAVE], [x,y])

    def test_only_an_immediate_live_public_match_is_accepted(self):
        s = self.s
        for args in ((0, GRAVE, 904), (1, GRAVE, 902), (0, BANISHED, 902), (0, GRAVE, 999)):
            s.event("GraveTop", *args, None)
            s.event("CardLockon", 0, GRAVE | 256, 1, None)
        s.event("GraveTop", 0, GRAVE, 902, None)
        s.event("CardLockon", 0, GRAVE, 1, None)
        s.event("CardLockon", 0, GRAVE | 256, 1, None)
        s.event("GraveTop", 0, GRAVE, 902, None)
        s.event("CardUpdate", 0, 0, 0, None)
        s.event("CardLockon", 0, GRAVE | 256, 1, None)
        with patch.object(self.game, "card", return_value=100):
            s.event("GraveTop", 0, GRAVE, 902, None)
            s.event("CardLockon", 0, GRAVE | 256, 1, None)
        s.event("CardMove", 902, self.grave, DECK << 1, None)
        s.event("GraveTop", 0, GRAVE, 902, None)
        s.event("CardLockon", 0, GRAVE | 256, 1, None)
        self.assertEqual(s.grave_marks, [])

    def covered_copy(self):
        g = self.grave
        initial = [["CardMove",0,DECK<<1,g | i<<6,mid] for i,mid in enumerate((8,9,7,7))]
        mark = ["CardLockon",0,GRAVE | 3<<8,1,0]
        rows = [mark,mark.copy(),["CardHappen",g | 3<<6,9,12<<16,9],
                ["CardMove",3<<16,g | 3<<6,1<<14,9],
                ["CardMove",3<<16,g | 1<<6,1<<14 | 2,7]]
        a = Arrivals()
        a.read(0,initial,())
        a.read(4,rows,[[6,2],[7,2],[8,4]],grave_marks=[[5,3]])
        book = Ledger(lambda *_:True)
        book.read(initial,arrivals=a)
        return book,rows,a

    def test_an_already_top_copy_survives_a_different_promotion(self):
        book,rows,a = self.covered_copy()
        first,source,other,top = book.about
        # Reverse inference without the ordered movement numbers can
        # suggest a different printing for both anonymous highlights.
        book.read(rows,aimed={4:(8,1),5:(8,1)},same={5},arrivals=a)
        self.assertEqual(book.about[4:],[0,other,source,source,top])
        self.assertNotIn(top,book.meant)
        self.assertEqual(book.at[0,GRAVE],[first,other])
        self.assertEqual(book.entries,{first:1,other:3})
        self.assertFalse(book.odd)

    def test_anonymous_highlight_cannot_displace_an_unrelated_copy(self):
        book,rows,a = self.covered_copy()
        book.rows.append(rows[0])
        self.assertTrue(book.retained_grave_top(rows,0,a))
        before = list(book.at[0,GRAVE])
        for i,j in ((0,1),(0,4),(1,1),(2,2),(3,4),(4,4)):
            rows[i][j] ^= 1
            self.assertIsNone(book.retained_grave_top(rows,0,a),(i,j))
            rows[i][j] ^= 1
        for target in (self.grave,self.grave | 2<<6):
            rows[-1][2] = target
            self.assertIsNone(book.retained_grave_top(rows,0,a))
        rows[-1][2] = self.grave | 1<<6
        self.assertIsNone(book.retained_grave_top(rows[:-1],0,a))
        with patch.dict(a.raised,{},clear=True):
            self.assertIsNone(book.retained_grave_top(rows,0,a))
        with patch.dict(a.by_row,{8:a.by_row[7]}):
            self.assertIsNone(book.retained_grave_top(rows,0,a))
        with patch.dict(a.by_row,{8:a.by_row[8]},clear=True):
            self.assertIsNone(book.retained_grave_top(rows,0,a))
        self.assertEqual(book.at[0,GRAVE],before)

    def test_grave_size_counts_moves_independently_of_known_prints(self):
        a = Arrivals()
        first, second = self.s.log
        a.read(0, [first, [*second[:4],0]], ())
        self.assertEqual(len(a.visible), 1)
        mark = ["CardLockon",0,GRAVE | 256,1,0]
        a.read(2, [mark], (), grave_marks=[[2,1]])
        self.assertEqual(a.origin(2), (1,0,GRAVE))
        fork = a.copy()
        fork.read(3, [["CardMove",0,self.grave,DECK<<1,0]], ())
        self.assertEqual(fork.grave_size, [1,0])
        self.assertEqual(a.grave_size, [2,0])
        with self.assertRaises(ValueError):
            fork.read(4, [["CardLockon",0,GRAVE,1,0]], (), grave_marks=[[4,1]])
        with self.assertRaises(ValueError):
            a.read(3, [mark], (), grave_marks=[[3,2]])

    def test_invalid_proofs_cannot_override_the_visible_stays(self):
        good = ["CardLockon",0,GRAVE | 256,1,0]
        a = Arrivals()
        a.read(0, self.s.log, ())
        for row in (["CardLockon",0,GRAVE,1,0], ["CardLockon",1,GRAVE | 256,1,0],
                    ["CardLockon",0,BANISHED | 256,1,0], ["CardLockon",0,GRAVE | 256,0,0],
                    ["CardLockon",0,GRAVE | 256,1,99], ["CardLockon",0,GRAVE | 256,True,0],
                    self.s.log[0]):
            with self.subTest(row=row), self.assertRaises(ValueError):
                a.copy().read(2, [row], (), grave_marks=[[2,1]])
        for marks in ([[2,3]], [[1,1]], [[2,True]], [[2,1],[2,1]]):
            with self.subTest(marks=marks), self.assertRaises(ValueError):
                a.copy().read(2, [good], (), grave_marks=marks)
        with self.assertRaises(ValueError):
            a.copy().read(2, [good], [[2,1]], grave_marks=[[2,1]])
        a.read(2, [good], ())
        self.assertIsNone(a.origin(2))
