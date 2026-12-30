"""Decisions constrained by counts, visible destinations and pile ordering."""
from collections import Counter
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from duelframe.shadow import base, extra, pending
from duelframe.shadow.shadow import Shadow


class HiddenGroup(unittest.TestCase):
    def setUp(self):
        self.s = s = Shadow.__new__(Shadow)
        s.cursor, s.him = 1, 1
        s.public = SimpleNamespace(said={"text": 58}, shown={base.DECK: ({}, {}), base.EXTRA: ({}, {})},
                                   chain=[], activating=None)
        self.piles = {base.DECK: [3, 5, 7], base.GRAVE: [5, 3], base.OUT: [9, 11], base.EXTRA: []}
        s.e = lambda k, p, z, *a: 0 if a else len(self.piles[z])
        s.pile = lambda p, z: self.piles[z]
        s.card = {3: 10, 5: 20, 7: 30}.__getitem__
        s.real = lambda uid: 0

    def test_anonymous_cost_requires_interchangeable_unseen_extra_slots(self):
        s = self.s
        s.him,s.cursor,s.next = 1,2,0
        s.asked = [dict(end=4)]
        s.waiting = ("RunList",1,6,0,1)
        s.e = Mock(waiting=s.waiting)
        self.piles[base.EXTRA] = [3,5]
        exposed = set()
        s.e.side_effect = lambda op,p,z,*idx: (len(self.piles[z]) if op=="DuelGetCardNum"
                                              else int(z<7 or idx[0] in exposed))
        s.want = [["Idle",0,0,0,0],["CardHappen",16389,77,12<<16,77],
                  ["CardMove",1<<24,29,35|2<<6,0],["ChainSet",257,2,1,77]]
        s.uids = [0,7]
        s.public.activating = dict(uid=7,player=1,zone=2,card=77,effect=12)
        s.public.resolving,s.public.locked = None,[]
        s.uid = lambda *slot:7 if slot==(1,2,0) else 0
        s.card = {3:base.LARGE,5:base.LARGE,7:77}.get
        s.whose = lambda n:0
        s.way = lambda uid:0
        s.seat = SimpleNamespace(met=set(),visible={},stays={})
        s.told = set()
        s.book = SimpleNamespace(card=lambda n:(0,17),must=lambda n:None,about=[0,0,17,0])
        s.held,s.excluded,s.stay,s.shown = set(),set(),{},{}
        cards = [[base.LARGE,u,base.EXTRA,0,2064,0] for u in (3,5)]
        self.assertTrue(extra.anonymous_cost(s,cards))
        s.me,s.room,s.say,s.stats,s.stack = 0,True,None,Counter(),[]
        s.public.said = dict(text=293,mix=[])
        s.e.list.return_value = dict(items=cards,min=1,max=1,multi=False)
        s.up = lambda p,i: False
        s.paired = lambda n: None
        s.ordered_locks = set()
        self.assertEqual(s.ways(),[[("DuelListSetCardExData",0,1),("DuelListSetIndex",0)]])
        s.seat.met.add(3)
        self.assertEqual(len(s.ways()),2)
        s.seat.met.clear()
        for obj,k,val in ((s.want[2],1,0),(s.want[2],3,35),(s.want[2],4,55),(s.uids,1,5),
                          (s.uids,0,3),(s.want[3],3,2),(s.asked[0],"end",3),(cards[0],0,54),
                          (cards[0],1,5),(cards[1],2,base.DECK),(cards[1],4,24)):
            with self.subTest(k=k,val=val):
                old,obj[k] = obj[k],val
                self.assertFalse(extra.anonymous_cost(s,cards))
                obj[k] = old
        for collection,value in ((s.held,3),(s.excluded,(2,5)),(exposed,1),(s.seat.met,3),(s.told,5)):
            collection.add(value)
            self.assertFalse(extra.anonymous_cost(s,cards))
            collection.remove(value)
        for collection in (s.seat.visible,s.seat.stays,s.shown):
            collection[3] = base.LARGE
            self.assertFalse(extra.anonymous_cost(s,cards))
            collection.clear()
        for field,value in ((0,77),(3,1),(5,7)):
            changed = [row.copy() for row in cards]
            for row in changed:
                row[field] = value
            self.assertFalse(extra.anonymous_cost(s,changed))
        s.way = lambda uid:12 if uid==3 else 0
        self.assertFalse(extra.anonymous_cost(s,cards))
        s.way = lambda uid:0
        s.public.shown[base.EXTRA][1][5] = 0
        self.assertFalse(extra.anonymous_cost(s,cards))
        s.public.shown[base.EXTRA][1].clear()
        s.book.must = lambda n:"spell"
        self.assertFalse(extra.anonymous_cost(s,cards))

    def test_disclosed_deck_to_grave_group(self):
        cards = [(10, 3, base.DECK), (20, 5, base.DECK), (30, 7, base.DECK)]
        rows = [["CardMove", 0, 31, 33 | (i+2) << 6 | 1 << 14, name]
                for i, name in enumerate((30, 10, 20))] + [["DeckShuffle", 1, 0, 0, 0]]
        self.assertEqual(self.s.sent_from_deck(cards, rows, 1, 3), [1, 0, 2])
        for i, key, invalid in ((0, 1, 1), (0, 2, 30), (1, 3, 33), (2, 4, 0),
                                (2, 4, 11), (3, 1, 0)):
            old, rows[i][key] = rows[i][key], invalid
            self.assertIsNone(self.s.sent_from_deck(cards, rows, 1, 3))
            rows[i][key] = old
        self.assertIsNone(self.s.sent_from_deck(cards, rows, 1, 2))
        self.assertIsNone(self.s.sent_from_deck(cards, rows[:-1], 1, 3))
        self.piles[base.DECK].pop()
        self.assertIsNone(self.s.sent_from_deck(cards, rows, 1, 3))
        self.piles[base.DECK].append(11)
        self.assertIsNone(self.s.sent_from_deck(cards, rows, 1, 3))
        self.piles[base.DECK][-1] = 7
        self.s.real = lambda uid: 13
        self.assertIsNone(self.s.sent_from_deck(cards, rows, 1, 3))

    def test_mixed_main_and_extra_sends_keep_both_source_and_grave_order(self):
        s = self.s
        self.piles[base.DECK] = [3, 5]
        self.piles[base.EXTRA] = [7]
        cards = [(10, 3, base.DECK), (20, 5, base.DECK), (30, 7, base.EXTRA)]
        rows = [["CardMove", 0, src, 33 | (i+2) << 6 | 1 << 14, name]
                for i, (src, name) in enumerate(((31, 10), (29, 30), (31, 20)))]
        rows.append(["DeckShuffle", 1, 0, 0, 0])
        self.assertEqual(s.sent_from_deck(cards, rows, 3, 3), [1, 2, 0])
        for invalid in (31, 29 | 1 << 14, 29 + 64):
            rows[1][2] = invalid
            self.assertIsNone(s.sent_from_deck(cards, rows, 3, 3))
        rows[1][2] = 29
        s.e = lambda k, p, z, *args: 1 if args else len(self.piles[z])
        self.assertIsNone(s.sent_from_deck(cards, rows, 3, 3))

    def test_public_deck_sends_can_split_between_grave_and_banished(self):
        cards = [(10,3,base.DECK),(20,5,base.DECK),(30,7,base.DECK)]
        rows = [["CardMove",0,31,35 | 2 << 6 | 1 << 14,10],
                ["CardMove",0,31,35 | 3 << 6 | 1 << 14,20],
                ["CardMove",0,31,33 | 2 << 6 | 1 << 14,30],
                ["DeckShuffle",1,0,0,0]]
        self.assertEqual(self.s.sent_from_deck(cards,rows,3,3),[2,1,0])
        for i,bit in ((0,14),(1,6),(2,7),(2,0),(1,15)):
            rows[i][3] ^= 1 << bit
            self.assertIsNone(self.s.sent_from_deck(cards,rows,3,3))
            rows[i][3] ^= 1 << bit
        self.piles[base.OUT].append(13)
        for r, (z,i) in zip(rows,((base.OUT,3),(base.GRAVE,2),(base.OUT,4))):
            r[3] = 1 | z << 1 | i << 6 | 1 << 14
        self.assertEqual(self.s.sent_from_deck(cards,rows,3,3),[2,1,0])

    def test_initial_mandatory_pick_counts_towards_the_public_payment(self):
        s = self.s
        self.piles[base.DECK] = [3, 7]
        self.piles[base.HAND] = [5, 9]
        self.piles[base.GRAVE] = []
        s.uid = lambda p, z, i: self.piles[z][i]
        s.public.resolving = None
        s.public.activating = dict(uid=9, card=40, player=1, zone=base.HAND)
        s.card = {3:10,5:20,7:30,9:40}.__getitem__
        s.next, s.asked, s.stack = 0, [dict(end=5)], []
        s.want = [["CardHappen", 91 | 1 << 14, 40, 11 << 16, 40],
                  ["CardMove", 1 << 24, 31, 16417, 10], ["CardMove", 1 << 24, 27, 16481, 20],
                  ["DeckShuffle", 1, 0, 0, 0], ["ChainSet", 257, 13, 1, 40]]
        cards = [(20, 5, base.HAND), (10, 3, base.DECK), (30, 7, base.DECK)]
        def picked(kind, i):
            confirm = [("DuelDlgSetResult",1)] if kind==39 else []
            return SimpleNamespace(cursor=1, next=0, n=1, why=f"RunList 1 {kind}", offer=[5, 3, 7],
                                   ways=[confirm+[("DuelListSetCardExData", i, 1), ("DuelListSetIndex", i)]])
        self.assertEqual(s.sequential_send(cards, 6), dict(api="list", args=[1]))
        s.public.activating["uid"] = self.piles[base.HAND][1] = 0
        self.assertIsNone(s.sequential_send(cards, 6))
        s.public.activating["uid"] = self.piles[base.HAND][1] = 9
        s.real = lambda u: 9 if u == 3 else 0
        self.assertIsNone(s.sequential_send(cards, 6))
        self.assertIsNone(s.sequential_send(cards, 39))
        s.stack.append(picked(6, 1))
        self.assertIsNone(s.sequential_send(cards, 39))
        s.real = lambda u: 0
        self.assertEqual(s.sequential_send(cards, 39), dict(api="list", args=[0]))
        s.stack.append(picked(39, 0))
        self.assertEqual(s.sequential_send(cards, 39), dict(api="pass", args=[]))
        s.stack[-1].ways[0][0] = ("DuelDlgSetResult",0)
        self.assertIsNone(s.sequential_send(cards,39))
        del s.stack[-1].ways[0][0]
        self.assertIsNone(s.sequential_send(cards,39))
        s.stack[-1] = picked(39, 2)
        self.assertIsNone(s.sequential_send(cards, 39))
        s.stack.pop()
        for i, k in ((0, 4), (1, 3), (2, 1), (3, 1), (4, 3)):
            with self.subTest(row=i, field=k):
                s.want[i][k] ^= 1
                self.assertIsNone(s.sequential_send(cards, 39))
                s.want[i][k] ^= 1
        s.asked[0]["end"] = 4
        self.assertIsNone(s.sequential_send(cards, 39))

    def test_repeated_mandatory_rows_use_the_offer_at_each_original_pick(self):
        s = self.s
        self.piles[base.DECK] = [3,7,11]
        self.piles[base.HAND] = [5,9]
        self.piles[base.GRAVE] = []
        s.uid = lambda p,z,i:self.piles[z][i]
        s.card = {3:10,5:20,7:30,9:40,11:50}.__getitem__
        s.public.resolving = None
        s.public.activating = dict(uid=9,card=40,effect=11,player=1,zone=base.HAND)
        s.next,s.asked,s.stack = 0,[dict(end=7)],[]
        s.want = [["CardHappen",91|1<<14,40,11<<16,40],
                  ["CardMove",1<<24,31,16417,10],["CardMove",1<<24,27,16481,20],
                  ["CardMove",1<<24,31,16545,30],["CardMove",1<<24,31,16609,50],
                  ["DeckShuffle",1,0,0,0],["ChainSet",257,13,1,40]]
        for ids,index in (([5,7,3,11],2),([5,7,11,3],0),([11,7,3],1),([3,11,7],1)):
            cards = [(s.card(u),u,base.HAND if u==5 else base.DECK) for u in ids]
            self.assertEqual(s.sequential_send(cards,6),dict(api="list",args=[index]))
            s.stack.append(SimpleNamespace(cursor=1,next=0,n=1,why="RunList 1 6",offer=ids,
                ways=[[("DuelListSetCardExData",index,1),("DuelListSetIndex",index)]]))
        self.assertIsNone(s.sequential_send(cards,6))
        s.stack.pop()
        self.assertIsNone(s.sequential_send(cards+[(50,11,base.HAND)],6))
        self.assertIsNone(s.sequential_send(cards+[(40,11,base.DECK)],6))
        s.stack[0].offer.append(3)
        self.assertIsNone(s.sequential_send(cards,6))
        s.stack[0].offer.pop()
        for key,value in (("next",1),("n",0),("why","RunList 1 39"),("offer",[11,3,7])):
            prev = getattr(s.stack[-1],key)
            setattr(s.stack[-1],key,value)
            self.assertIsNone(s.sequential_send(cards,6))
            setattr(s.stack[-1],key,prev)
        s.stack[-1].ways[0][-1] = ("DuelListSetIndex",0)
        self.assertIsNone(s.sequential_send(cards,6))

    def test_hidden_extra_group_consumes_only_free_slots(self):
        cards = [(9, uid, base.EXTRA) for uid in (3, 5, 7, 9)]
        s = self.s
        s.public.said["text"] = 70
        self.piles[base.EXTRA] = [3, 5, 7, 9]
        s.held, s.stay = {5}, {}
        s.shown = {}
        s.free = lambda uid: True
        rows = [["CardMove", 0, 29, 35 | (i+2) << 6, 0] for i in range(3)]
        rows.append(["CardMove", 0, 28, 34 | 1 << 14, 7])
        self.assertEqual(s.hidden_extra_group(cards, rows, 1, 4), [0, 2, 3])
        for i, key, invalid in ((0, 1, 1), (1, 2, 28), (1, 3, 35), (2, 4, 7)):
            old, rows[i][key] = rows[i][key], invalid
            self.assertIsNone(s.hidden_extra_group(cards, rows, 1, 4))
            rows[i][key] = old
        s.stay[7] = 10
        self.assertIsNone(s.hidden_extra_group(cards, rows, 1, 4))
        s.stay.clear()
        s.public.shown[base.EXTRA][1][7] = 0
        self.assertIsNone(s.hidden_extra_group(cards, rows, 1, 4))

    def test_two_anonymous_reveals_are_two_instances(self):
        s = self.s
        s.first = lambda k: k
        self.piles[base.GRAVE] = [11, 7, 5]
        self.piles[base.DECK] = [3, 9]
        s.card = {3: 8, 5: 8, 7: 8, 11: 9}.__getitem__
        cards = [(8, 3, base.DECK), (8, 5, base.GRAVE), (8, 7, base.GRAVE)]
        rows = [["CardLockon", 1, base.GRAVE | 2 << 8, 1, 0] for _ in range(2)]
        rows += [["CardLockon", 1, base.DECK, 2, 8], ["CardMove", 3 << 16, 31, 1, 8]]
        self.assertEqual(s.mixed_reveal(cards, rows, 3), [2, 1, 0])
        self.assertIsNone(s.mixed_reveal(cards + [(9, 11, base.GRAVE)], rows, 3))
        s.public.shown[base.DECK][1][9] = 0
        self.assertIsNone(s.mixed_reveal(cards, rows, 3))
        s.public.shown[base.DECK][1].clear()
        for j, field, value in ((0, 1, 0), (1, 2, base.GRAVE), (2, 4, 7), (2, 3, 1)):
            old, rows[j][field] = rows[j][field], value
            self.assertIsNone(s.mixed_reveal(cards, rows, 3))
            rows[j][field] = old

    def test_a_copy_already_at_the_top_precedes_a_promoted_grave_copy(self):
        s = self.s
        s.first = lambda n:8 if n==10 else n
        self.piles[base.GRAVE] = [11,7,5]
        self.piles[base.DECK] = [3,9]
        s.card = {3:8,5:8,7:10,11:9}.__getitem__
        s.seat = SimpleNamespace(stays={5:(5,1,base.GRAVE,8),7:(2,1,base.GRAVE,10)})
        s.arrivals = SimpleNamespace(raised={3:s.seat.stays[7]})
        s.public.said = dict(text=754,mix=[])
        s.public.resolving = 1
        s.public.chain = [dict(state=1,number=1,player=1,zone=4,card=16)]
        s.cursor,s.next,s.asked = 2,0,[dict(end=6)]
        s.stack,s.waiting = [],("RunList",1,9,0,1)
        cards = [(8,3,base.DECK),(10,7,base.GRAVE),(8,5,base.GRAVE)]
        rows = [["CardLockon",1,base.GRAVE | 2 << 8,1,0] for _ in range(2)]
        rows.extend([["CardLockon",1,base.DECK,2,8],["CardMove",3 << 16,31,1,8]])
        s.want = [["ChainRun",257,4,1,16],["ChainStep",257,4,0,16],*rows]
        self.assertEqual(s.mixed_reveal(cards,rows,3),[2,1,0])
        self.assertEqual(s.mixed_reveal(cards[::-1],rows,3),[0,1,2])
        rows[2][4] = 10
        self.assertIsNone(s.mixed_reveal(cards,rows,3))
        rows[2][4] = 8
        self.piles[base.DECK].append(5)
        self.assertIsNone(s.mixed_reveal(cards,rows,3))
        self.piles[base.DECK].pop()
        s.stack = [SimpleNamespace(cursor=2,why="RunList 1 6")]
        self.assertIsNone(s.mixed_reveal(cards,rows,3))
        s.stack.append(SimpleNamespace(cursor=2,why="RunDialog 3 93"))
        self.assertIsNone(s.mixed_reveal(cards,rows,3))
        s.stack = [SimpleNamespace(cursor=1,why="RunDialog 4 1")]
        self.assertEqual(s.mixed_reveal(cards,rows,3),[2,1,0])
        s.public.chain[0]["zone"] = 3
        self.assertIsNone(s.mixed_reveal(cards,rows,3))
        s.public.chain[0]["zone"] = 4
        s.arrivals.raised = {2:s.seat.stays[7],3:s.seat.stays[5]}
        self.assertEqual(s.mixed_reveal(cards,rows,3),[1,2,0])
        s.asked[0]["end"] = 3
        self.assertIsNone(s.mixed_reveal(cards,rows,3))
        s.asked[0]["end"] = 6
        for marks in ({2:s.seat.stays[7]}, {3:s.seat.stays[5]}, {3:(20,1,base.GRAVE,10)},
                      {2:s.seat.stays[7],3:s.seat.stays[7]}, {3:s.seat.stays[7],4:s.seat.stays[5]}):
            s.arrivals.raised = marks
            self.assertIsNone(s.mixed_reveal(cards,rows,3))

    def test_public_amount_can_include_the_activating_card(self):
        s = self.s
        s.waiting = ("RunDialog", 13, 97, 0x0313014B, 1)
        self.piles[base.OUT] = []
        s.card = {5: 8, 3: 7}.__getitem__
        s.public.activating = dict(uid=3, card=7, player=1, zone=base.GRAVE)
        s.want = [["CardHappen", 97 | 1 << 14, 7, 12 << 16, 7],
                  ["CardMove", 1 << 24, 97 | 1 << 14, 35 | 1 << 14, 7],
                  ["CardMove", 1 << 24, 33 | 1 << 14, 99 | 1 << 14, 8],
                  ["ChainSet", 257, base.GRAVE, 1, 7]]
        self.assertTrue(s.inclusive_payment(2))
        self.assertEqual(s.paid_count(), 2)
        s.want[-1][3] = 99
        self.assertFalse(s.inclusive_payment(2))
        s.want[-1][3] = 1
        s.want[1][3] += 40 << 6
        s.want[2][3] += 40 << 6
        self.assertFalse(s.inclusive_payment(2))
        s.want[1][3] -= 40 << 6
        s.want[2][3] -= 40 << 6
        s.want[-1][-1] = 99
        self.assertFalse(s.inclusive_payment(2))
        self.assertEqual(s.paid_count(), 1)
        s.want.pop()
        self.assertFalse(s.inclusive_payment(2))

    def test_amount_binding_preserves_verified_bits_and_requires_consistent_bounds(self):
        work = bytearray(base.LOW)
        prompt = ("RunDialog", 13, 97, 0x0313014B, 1)
        for offset, value in ((pending.OPERATION, 0x15), (pending.DIALOG_PLAYER, 1), (pending.DIALOG_KIND, 13),
                              (pending.STAGE, 2), (pending.COST_MASK, 8)):
            struct.pack_into("<I", work, offset, value)
        before = bytes(work)
        self.assertFalse(pending.payment(work, prompt, 1, 1))
        for offset, value in ((pending.DIALOG_KIND, 2), (pending.DIALOG_PLAYER, 0),
                              (pending.STAGE, 0), (pending.COST_MASK, 12), (pending.OPERATION, pending.BLIND_GROUP)):
            struct.pack_into("<I", work, offset, value)
            self.assertFalse(pending.payment(work, prompt, 1, 1, includes_source=True))
            work[:] = before
        self.assertTrue(pending.payment(work, prompt, 1, 1, includes_source=True))
        self.assertEqual(pending.word(work, pending.COST_MASK), 10)
        self.assertFalse(pending.payment(work, prompt, 1, 1, includes_source=True))

    def test_verified_source_can_follow_non_cost_animations(self):
        s = self.s
        s.next, s.asked = 0, [dict(end=3)]
        s.public.activating = dict(uid=17)
        s.waiting = ("RunDialog", 13, 97, 0x0313014B, 1)
        before = SimpleNamespace(cursor=1, next=0, waiting=("RunDialog", 2, 1, 65553, 0),
                                 n=1, ways=[[("DuelDlgSetResult", 1)]])
        s.stack = [before, SimpleNamespace(cursor=1, next=0, waiting=s.waiting)]
        self.assertTrue(s.confirmed_source(1))
        for operation, stage in ((7, 3), (13, 2)):
            work = bytearray(base.LOW)
            for at, value in ((pending.OPERATION, operation), (pending.STAGE, stage), (pending.DIALOG_KIND, 13),
                              (pending.DIALOG_PLAYER, 1), (pending.COST_MASK, 8)):
                struct.pack_into("<I", work, at, value)
            original = bytes(work)
            self.assertFalse(pending.payment(work, s.waiting, 1, 1, confirmed_source=True))
            self.assertEqual(original, bytes(work))
            self.assertTrue(pending.payment(work, s.waiting, 1, 1, includes_source=True, confirmed_source=True))
            self.assertEqual(pending.word(work, pending.COST_MASK), 10)
            self.assertEqual(sum(a != b for a, b in zip(original, work)), 1)
        s.public.activating = dict(uid=19)
        self.assertFalse(s.confirmed_source(1))
        s.public.activating = dict(uid=17)
        self.assertFalse(s.confirmed_source(2))
        before.next += 1
        self.assertFalse(s.confirmed_source(1))
        before.next = 0
        before.ways[0] = [("DuelDlgSetResult", 0)]
        self.assertFalse(s.confirmed_source(1))

    def test_active_source_is_not_another_listed_copy_of_it(self):
        s = self.s
        s.next, s.asked = 0, [dict(end=4)]
        s.waiting = ("RunList", 1, 9, 0, 1)
        s.public.activating = dict(uid=3, card=7, player=1, zone=base.GRAVE)
        self.piles[base.GRAVE] = [5, 7, 3]
        self.piles[base.OUT] = []
        s.card = {5: 8, 3: 7, 7: 7}.__getitem__
        s.stack = [SimpleNamespace(cursor=1, n=1, waiting=("RunDialog", 13, 97, 0x0311014B, 1),
                                   ways=[[("DuelDlgSetResult", 2)]])]
        at = lambda z, i: 1 | z << 1 | i << 6 | 1 << 14
        s.want = [["CardHappen", at(16, 2), 7, 12 << 16, 7],
                  ["CardMove", 1 << 24, at(16, 2), at(17, 0), 7],
                  ["CardMove", 1 << 24, at(16, 1), at(17, 1), 8],
                  ["ChainSet", 257, base.GRAVE, 1, 7]]
        cards = [(7, 7, base.GRAVE), (8, 5, base.GRAVE)]
        self.assertEqual(s.payment_members(cards, 1, [3, 5]), [1])
        s.public.said = dict(text=86)
        s.stack = [SimpleNamespace()]
        self.assertEqual(s.payment_members(cards, 1, [3, 5], fixed=True), [1])
        s.public.said = dict(text=58)
        self.assertIsNone(s.payment_members(cards, 1, [3, 5], fixed=True))
        s.stack = [SimpleNamespace(cursor=1, n=1, waiting=("RunDialog", 13, 97, 0x0311014B, 1),
                                   ways=[[("DuelDlgSetResult", 2)]])]
        self.assertIsNone(s.payment_members(cards, 1, [7, 5]))
        self.assertIsNone(s.payment_members(cards, 1, [3, 7]))
        self.assertIsNone(s.payment_members([*cards, cards[1]], 1, [3, 5]))
        self.assertIsNone(s.payment_members([(7, 3, base.GRAVE), *cards], 1, [3, 5]))
        s.asked[0]["end"] -= 1
        self.assertIsNone(s.payment_members(cards, 1, [3, 5]))
        self.piles[base.GRAVE] = [5, 7, 9, 3]
        s.card = {5: 8, 7: 9, 9: 8, 3: 7}.__getitem__
        cards = [(8, 5, base.GRAVE), (8, 9, base.GRAVE)]
        s.want[0][1] = s.want[1][2] = at(16, 3)
        s.want[2][2] = at(16, 2)
        for remaining, expected in [([9, 8], [0]), ([8, 9], [1]), ([9, 9], None)]:
            board = [dict(player=1, locate=base.GRAVE, card_id=c, index=i) for i, c in enumerate(remaining)]
            s.asked = [dict(end=4, said=[dict(frame=dict(board=dict(cards=board)))])]
            self.assertEqual(s.payment_members(cards, 1, [3, 9]), expected)
