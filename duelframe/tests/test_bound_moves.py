"""The same public reference resolves before any duplicate-card heuristics."""
from collections import Counter
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from duelframe.shadow import piles
from duelframe.shadow.base import GRAVE, HAND, OUT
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

    def test_tribute_extends_the_reported_top_but_not_the_grave_menu(self):
        s = self.s
        tribute = ["CardMove",8<<16,slot(1,HAND,1,False),slot(1,GRAVE,4),73]
        payment = ["CardMove",0,slot(1,GRAVE,4),slot(1,OUT),20]
        s.want = [tribute,payment]
        uid,card = s.uid,s.card
        s.uid = lambda p,z,i:11 if (p,z,i)==(1,HAND,1) else uid(p,z,i)
        s.card = lambda u:73 if u==11 else card(u)
        s.arrivals.by_row = {1:s.seat.stays[5]}
        self.assertEqual(piles.moving_instances(s),{1:5})
        s.was = lambda at,n:at
        for menu in (self.menu[:3],self.menu[:3][::-1]):
            picks = s.chosen(menu,s.want,[11,3],through=2)
            self.assertEqual([menu[i][1] for i in s.copies(menu,picks)],[5])
        for i in (1,4):
            menu = [(*self.menu[1],(1,GRAVE,i))]
            self.assertEqual(s.chosen(menu,s.want,[11,3],through=2),[0] if i==1 else [])
        for i,j,bad in ((0,3,slot(1,GRAVE,5)),(0,3,slot(0,GRAVE,4)),
                        (0,3,slot(1,GRAVE,4,False)),(0,4,0),
                        (1,2,slot(1,GRAVE,5)),(1,4,91)):
            old,s.want[i][j] = s.want[i][j],bad
            self.assertEqual(piles.moving_instances(s),{},(i,j))
            s.want[i][j] = old
        s.asked[0]["end"] = 1
        self.assertEqual(piles.moving_instances(s),{})

    def test_prior_departure_lowers_the_reported_top(self):
        s = self.s
        s.want[1][2] = slot(1,GRAVE,3)
        self.assertEqual(piles.moving_instances(s),{0:9})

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

    def group(self):
        s = self.s
        s.cursor = 2
        s.public.resolving = 1
        s.public.activating = None
        s.public.chain = [dict(number=1,player=1,zone=7,card=40,state=1)]
        s.first = lambda mid:20 if mid == 21 else mid
        s.uid = lambda p,z,i: self.uids[i] if (p,z)==(1,GRAVE) else 0
        s.want = [["ChainRun",257,7,1,40],["ChainStep",257,7,0,40]]
        for k,(u,i) in enumerate(((5,1),(7,1))):
            dest = slot(1,k)
            s.want.extend([["CardMove",3<<16,slot(1,GRAVE,i),dest,20],
                           ["RunSpSummon",dest,0,0,20],["CutinSuccess",1,0,132,20]])
        s.want.append(["ChainEnd",257,7,1,40])
        s.arrivals.by_row = {2:s.seat.stays[5],5:s.seat.stays[7]}
        s.asked[0]["end"] = len(s.want)
        return s

    def test_multiple_revivals_preserve_each_arrival_across_success_messages(self):
        s = self.group()
        s.chosen = s.copies = Mock(side_effect=AssertionError("a receipt must supersede name ranking"))
        for rows in (self.menu,self.menu[::-1],[(21,7,GRAVE),(20,3,GRAVE),(21,5,GRAVE)]):
            picks = s.revived_group(rows,s.want[2:],[],1,2)
            self.assertEqual([rows[i][1] for i in picks],[5,7])
        self.assertIsNone(s.revived_group(self.menu,s.want[2:],[],3,3))
        self.assertIsNone(s.revived_group(self.menu,s.want[2:],[],1,1))

    def test_each_summon_requires_the_same_link_slot_and_one_legal_instance(self):
        s = self.group()
        verify = lambda: piles.revival_members(s,self.menu,s.want[2:])
        for at,k in ((0,3),(1,1),(3,1),(4,4),(5,2),(5,3),(6,4),(7,3),(8,2)):
            s.want[at][k] ^= 1
            self.assertFalse(verify(),(at,k))
            s.want[at][k] ^= 1
        s.arrivals.by_row[5] = s.seat.stays[3]
        self.assertEqual(verify(),[])
        s.arrivals.by_row[5] = s.seat.stays[7]
        self.assertEqual(piles.revival_members(s,self.menu*2,s.want[2:]),[])
        self.assertEqual(piles.revival_members(s,self.menu[:2],s.want[2:]),[])
        s.asked[0]["end"] -= 1
        self.assertIsNone(verify())
        s.asked[0]["end"] += 1
        s.want[5][3] = s.want[6][1] = s.want[2][3]
        self.assertEqual(verify(),[])

    def test_summon_modifiers_do_not_change_which_physical_cards_were_revived(self):
        s = self.group()
        for flags in (4,0x24,0x84,0xa4,0x104,0x184,0x204,0x4004):
            s.want[4][3] = s.want[7][3] = flags
            self.assertEqual(s.revived_group(self.menu,s.want[2:],[],1,2),[1,2])
            self.assertEqual(s.want[4][3],flags)
            self.assertEqual(s.want[7][3],flags)
        for bad in (0,0x180,0x185,0x10004,-12,None,True):
            s.want[7][3] = bad
            self.assertEqual(s.revived_group(self.menu,s.want[2:],[],1,2),[])

    def test_a_second_banished_card_must_still_be_public(self):
        s = self.group()
        s.pile = lambda p,z:self.uids if (p,z)==(1,OUT) else []
        s.uid = lambda p,z,i:self.uids[i] if (p,z)==(1,OUT) else 0
        s.up = lambda p,i:True
        self.menu = [(c,u,OUT) for c,u,_ in self.menu]
        for row in (2,5):
            s.want[row][2] = slot(1,OUT,1)
        s.seat.stays = {u:(u,1,OUT,s.card(u)) for u in self.uids}
        s.arrivals.by_row = {2:s.seat.stays[5],5:s.seat.stays[7]}
        self.assertEqual(s.revived_group(self.menu,s.want[2:],[],1,2),[1,2])
        s.up = lambda p,i:i!=2
        self.assertEqual(s.revived_group(self.menu,s.want[2:],[],1,2),[])

    def test_absent_numbered_copy_never_reaches_generic_name_ranking(self):
        s = self.group()
        s.stack,s.say,s.waiting = [],None,("RunList",1,74,0,1)
        s.whose = lambda i:{2:5,5:7}.get(i,0)
        s.public.said = dict(text=285,mix=[])
        s.items = lambda:self.menu[:2]
        s.e = Mock(side_effect=s.e)
        s.e.list.return_value = dict(min=1,max=2,multi=True)
        s.chosen = s.copies = Mock(side_effect=AssertionError("duplicate fallback"))
        self.assertEqual(s.revived_group(s.items(),s.want[2:],[5,0,0,7,0,0],1,2),[])
        self.assertEqual(s.ways(),[])
        del s.arrivals.by_row[5]
        self.assertEqual(s.ways(),[])
        s.arrivals.by_row.clear()
        s.chosen = lambda *args,**kw:[0,1]
        s.copies = lambda cards,picks:picks
        self.assertEqual(s.revived_group(s.items(),s.want[2:],[],1,2),[0,1])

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
