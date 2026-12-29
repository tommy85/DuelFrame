"""The same public reference resolves before any duplicate-card heuristics."""
from collections import Counter
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from duelframe.shadow import piles
from duelframe.shadow.base import GRAVE, OUT
from duelframe.shadow.shadow import Shadow


def slot(p, zone, index=0, visible=True):
    return p | zone << 1 | index << 6 | int(visible) << 14


class VisibleTransfers(TestCase):
    def setUp(self):
        self.s = s = Shadow.__new__(Shadow)
        s.me, s.him, s.cursor, s.next, s.stats = 0, 1, 0, 0, Counter()
        self.uids = [3,5,7,9]
        names = {3:20,5:20,7:20,9:91}
        s.card = names.get
        s.seat = SimpleNamespace(stays={k:(k,1,GRAVE,v) for k,v in names.items()}, pile_entry={})
        s.pile = lambda p,z: self.uids if (p,z) == (1,GRAVE) else []
        s.public = SimpleNamespace(shown={})
        s.arrivals = piles.Arrivals()
        s.arrivals.by_row = {0:s.seat.stays[9],1:s.seat.stays[5]}
        s.want = [["CardMove",1<<24,slot(1,GRAVE,3-i),slot(1,OUT,i),s.card(u)] for i,u in enumerate((9,5))]
        s.uids = [0,0]
        s.asked = [dict(end=len(s.want))]
        s.uid = lambda p,z,i:s.pile(p,z)[i]
        s.e = lambda name,p,z:len(s.pile(p,z))
        self.menu = [(s.card(uid),uid,GRAVE) for uid in self.uids]
        s.was = Mock(side_effect=AssertionError("a post-move slot is not the old instance"))
        s.departed_copy = Mock(side_effect=AssertionError("a public arrival cannot be re-ranked"))

    def test_batch_and_successive_lists_select_the_same_instance(self):
        s = self.s
        # The displayed slot is 2. The public arrival says the copy
        # which used to be at index 1, even if all printings are equal.
        about = [9,5]
        for menu in (self.menu,list(reversed(self.menu))):
            picks = s.chosen(menu,s.want,about)
            self.assertEqual([menu[i][1] for i in s.copies(menu,picks)],about)
            self.assertEqual(s.chosen(menu[:0],s.want,about),[])
        self.assertEqual(s.chosen(self.menu[:3],s.want,about,taken=[9]),[1])
        self.assertEqual(s.chosen(self.menu[2:3],s.want,about,taken=[9]),[])
        self.assertEqual(s.chosen(self.menu[:2]+[self.menu[1]],s.want,about,taken=[9]),[])

    def test_a_field_selection_before_pile_exits_preserves_their_order(self):
        s = self.s
        field = (1,3,0)
        s.want.insert(0,["CardMove",1<<24,slot(*field),slot(1,OUT),73])
        s.asked[0]["end"] += 1
        s.arrivals.by_row = {1:s.seat.stays[9],2:s.seat.stays[5]}
        menu = [(*x,(1,GRAVE,i)) for i,x in enumerate(self.menu)] + [(73,11,3,field)]
        self.assertEqual(s.chosen(menu,s.want,[11,9,5]),[4,3,1])

    def test_physical_location_is_checked_before_matching(self):
        s = self.s
        for slot_ in ((1,GRAVE,-1),(0,GRAVE,1),(1,GRAVE,2),(1,OUT,1)):
            menu = [(*row,slot_ if i==1 else (1,GRAVE,i)) for i,row in enumerate(self.menu)]
            self.assertEqual(s.chosen(menu,s.want,[9,5],taken=[9]),[],slot_)
        s.want[1][3] = slot(1,GRAVE,1)
        self.assertEqual(piles.moving_instances(s),{0:9})
        self.uids[3] = 10
        s.seat.stays[10] = s.seat.stays[9]
        s.card = lambda u:91 if u == 10 else 20
        self.assertEqual(piles.moving_instances(s),{})

    def test_only_bind_within_this_prompt_and_this_pile(self):
        s = self.s
        self.assertEqual(piles.moving_instances(s),{0:9,1:5})
        s.asked[0]["end"] = 1
        self.assertEqual(piles.moving_instances(s),{0:9})
        s.asked[0]["end"] = 2
        s.want[0][0] = "ChainEnd"
        self.assertEqual(piles.moving_instances(s),{})
        s.want[0][0] = "CardMove"
        s.arrivals.by_row[1] = (5,0,GRAVE,20)
        self.assertEqual(piles.moving_instances(s),{0:9})
        s.arrivals.by_row[1] = s.seat.stays[5]
        s.seat.stays[7] = s.seat.stays[5]
        self.assertEqual(piles.moving_instances(s),{0:9})
        s.arrivals = None
        self.assertEqual(piles.moving_instances(s),{})

    def test_an_unresolved_earlier_move_cannot_steal_a_later_bound_copy(self):
        s = self.s
        s.want[0][4] = 20
        s.arrivals.by_row[0] = (4,1,GRAVE,20)
        s.was = lambda at,n:at
        for earlier in (0,5):
            with self.subTest(earlier=earlier):
                chosen = s.chosen(self.menu,s.want,[earlier,5])
                self.assertEqual(chosen,[0,1])
                self.assertEqual(s.chosen(self.menu,s.want,[earlier,5],taken=[5]),[0])

    def test_banished_backs_cannot_supply_a_name(self):
        s = self.s
        s.pile = lambda p,z:self.uids if (p,z) == (1,OUT) else []
        s.up = lambda p,i:i != 2
        s.seat.stays = {u:(u,1,OUT,s.card(u)) for u in self.uids}
        s.arrivals.by_row = {0:s.seat.stays[7],1:s.seat.stays[5]}
        s.want = [["CardMove",0,slot(1,OUT,i),slot(1,GRAVE),20] for i in (2,1)]
        self.assertEqual(piles.moving_instances(s),{1:5})
        s.want[1][2] = slot(1,OUT,1,False)
        self.assertEqual(piles.moving_instances(s),{})
