"""Partial face-up exits and the hidden payment are distinct evidence."""

from collections import Counter
from copy import deepcopy
import ctypes
from types import SimpleNamespace
import unittest

from duelframe.shadow import engine as d, extra
from duelframe.shadow.base import EXTRA, EXTRA_MONSTERS, OUT
from duelframe.shadow.shadow import Shadow


class LocalOrder:
    def __init__(self):
        self.work = ctypes.create_string_buffer(d.LOW)
        self.events, self.busy = [], {}
        self.waiting = ("RunList",1,75,0,1)
        self.own = [2,4,6]
        self.other = [3,5,7]
        self.reported = {}
        self.moves = [(3,157,35), (5,93,99), (6,156,16418), (2,92,16482)]
        self.end = (d.VIEWS.index("ChainEnd"),257,7,9 << 16 | 1,1,1)
        self.same_step = False
        self.calls = []
        self.up = set()

    def list(self):
        return dict(min=1,max=3,multi=1,items=[(self.reported.get(u,0),u,EXTRA) for u in self.other])

    def __call__(self, key, player, zone, *index):
        if key == "DuelGetCardFace":
            return int((player,index[0]) in self.up)
        return 0 if zone == OUT else 3

    def respond(self, waiting, calls):
        assert self.waiting == waiting
        self.calls.append(calls)
        self.waiting = None

    def step(self):
        i = self.work[0][0]
        if i == len(self.moves):
            if self.end and not self.same_step:
                self.events.append(self.end)
            return 0
        self.events.append((d.VIEWS.index("CardMove"),*self.moves[i],1,1))
        if i+1 == len(self.moves) and self.end and self.same_step:
            self.events.append(self.end)
        self.work[0] = i+1
        return 0


class PairedExtra(unittest.TestCase):
    def setUp(self):
        e = self.e = LocalOrder()
        s = self.s = Shadow.__new__(Shadow)
        s.me, s.him, s.e, s.waiting, s.stats = 0,1,e,e.waiting,Counter()
        self.names = dict(zip([2,4,6,3,5,7],sorted(EXTRA_MONSTERS)[:6]))
        self.names[9] = 61
        s.shown = {u:self.names[u] for u in e.other}
        s.public = SimpleNamespace(said=dict(text=70), resolving=1,
                        chain=[dict(number=1,player=1,zone=7,card=61,uid=9,state=1)],shown={EXTRA:({}, {})})
        s.want = [["ChainRun",257,7,1,61],["ChainStep",257,7,0,61],
                  ["CardMove",0,29,35,0],["CardMove",0,29,99,0],
                  ["CardMove",0,156,16418,self.names[4]],["CardMove",0,92,16482,self.names[6]],
                  ["ChainEnd",257,7,1,61]]
        s.next, s.cursor, s.asked = 0,2,[dict(end=len(s.want))]
        s.free = lambda u: False
        s.real = lambda u: 0
        s.held, s.stay, s.excluded = set(),{},set()
        s.card = self.names.__getitem__
        s.first = lambda n:n
        s.pile = lambda p,z:list(e.other if p else e.own)
        def exchange(p,z,i,j):
            self.assertEqual((p,z),(0,EXTRA))
            e.own[i],e.own[j] = e.own[j],e.own[i]
        s.exchange = exchange
        self.cards = [(self.names[u],u,EXTRA) for u in e.other]
        self.calls = d.submit(e,"RunList",75,dict(api="multi",args=[0,1]))

    def test_batch_has_one_proven_order_and_preserves_instances(self):
        before = deepcopy(self.s.shown)
        self.assertEqual(self.s.hidden_extra_group(self.cards,self.s.want[2:],1,3), [0,1])
        extra.paired_selection(self.s,self.calls)
        self.assertEqual(self.e.own,[6,2,4])
        self.assertEqual(self.e.other,[3,5,7])
        self.assertEqual(self.s.shown,before)
        self.assertEqual(self.e.calls,[self.calls])
        self.assertFalse(self.e.events)
        self.assertEqual(self.e.waiting,self.s.waiting)
        self.assertEqual(self.e.work[0],b"\0")

    def test_observed_instance_is_not_a_free_anonymous_candidate(self):
        s = self.s
        for field, changed in (("held",{5}),("stay",{7:4}),("shown",{3:self.names[3]}),
                               ("excluded",{(2,5)}),("real",lambda u:self.names[5] if u == 5 else 0)):
            old = getattr(s,field)
            setattr(s,field,changed)
            self.assertIsNone(s.hidden_extra_group(self.cards,s.want[2:],1,3))
            setattr(s,field,old)
        self.e.up.add((1,0))
        self.assertIsNone(s.hidden_extra_group(self.cards,s.want[2:],1,3))

    def test_a_named_item_must_bind_to_that_print_or_its_base_illustration(self):
        e,s = self.e,self.s
        e.reported[3] = self.names[7]
        extra.paired_selection(s,self.calls)
        self.assertEqual(e.calls,[])
        self.assertEqual(e.own,[2,4,6])
        base = self.names[3] + 50000
        s.first = lambda n:base if n == self.names[3] else n
        e.reported = {3:base,5:self.names[5]}
        extra.paired_selection(s,self.calls)
        self.assertEqual(e.own,[6,2,4])

    def test_hidden_payment_must_have_the_committed_members_without_an_order_assumption(self):
        s,e = self.s,self.e
        for uid in (7,99):
            e.moves[0] = (uid,157,35)
            extra.paired_selection(s,self.calls)
            self.assertEqual(e.own,[2,4,6])
        e.moves[:2] = [(5,157,35),(3,93,99)]
        for field, protected in (("held",{5}),("stay",{3:5}),("excluded",{(3,5)})):
            old = getattr(s,field)
            setattr(s,field,protected)
            n = len(e.calls)
            extra.paired_selection(s,self.calls)
            self.assertEqual(e.own,[2,4,6])
            self.assertEqual(len(e.calls),n)
            setattr(s,field,old)
        extra.paired_selection(s,self.calls)
        self.assertEqual(e.own,[6,2,4])

    def test_partial_or_unrelated_group_does_not_move_anything(self):
        s = self.s
        for i,j,x in ((0,4,0),(1,1,0),(2,4,1),(3,3,35),(4,2,92),(4,4,0),(5,3,99),(6,3,2)):
            was = s.want[i][j]
            s.want[i][j] = x
            self.assertIsNone(s.hidden_extra_group(self.cards,s.want[2:],1,3))
            extra.paired_selection(s,self.calls)
            s.want[i][j] = was
        s.asked[0]["end"] -= 1
        extra.paired_selection(s,self.calls)
        self.assertEqual(self.e.calls, [])
        s.asked[0]["end"] += 1
        extra.paired_selection(s, self.calls[:-2]+self.calls[-1:])
        self.e.up.add((0,2))
        extra.paired_selection(s, self.calls)
        self.assertEqual(self.e.calls, [])
        self.assertEqual(self.e.own,[2,4,6])

    def test_stalled_or_incompatible_local_group_fails_without_a_partial_exchange(self):
        for moves in ([], self.e.moves[:3], self.e.moves[:3]+[(6,92,16482)]):
            self.e.moves = moves
            extra.paired_selection(self.s, self.calls)
            self.assertEqual(self.e.own,[2,4,6])
            self.assertEqual(self.e.work[0],b"\0")

    def test_only_the_exact_observed_chain_end_closes_the_batch(self):
        e,s = self.e,self.s
        correct = e.end
        for end in (None, (correct[0],257,7,17 << 16 | 1,1,1),
                    (correct[0],257,7,9 << 16 | 2,1,1), (correct[0],257,5,9 << 16 | 1,1,1)):
            e.end = end
            extra.paired_selection(s,self.calls)
            self.assertEqual(e.own,[2,4,6])
        e.end = correct
        e.moves.append((4,28,16546))
        extra.paired_selection(s,self.calls)
        self.assertEqual(e.own,[2,4,6])
        e.moves.pop()
        s.public.chain.append(dict(s.public.chain[0], state=2))
        extra.paired_selection(s,self.calls)
        self.assertEqual(e.own,[2,4,6])
        s.public.chain.pop()
        e.same_step = True
        extra.paired_selection(s,self.calls)
        self.assertEqual(e.own,[6,2,4])

    def test_an_ambiguous_duplicate_is_not_chosen_by_name(self):
        self.names[2] = self.names[4]
        extra.paired_selection(self.s, self.calls)
        self.assertEqual(self.e.own,[2,4,6])
