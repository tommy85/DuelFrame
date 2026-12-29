"""Use a visible departure before inferring which same-print card left."""
from collections import Counter
from types import SimpleNamespace
import unittest

from duelframe.shadow import piles
from duelframe.shadow.base import GRAVE, OUT, HAND
from duelframe.shadow.rules import Rules


def slot(p, z, i=0, *, up=True):
    return p | z << 1 | i << 6 | int(up) << 14


class DepartureEvidence(unittest.TestCase):
    def scene(self, p=0, z=GRAVE):
        s = Rules()
        self.order = [24+p,34+p,44+p]
        self.names = dict(zip(self.order,(100,900,100)))
        self.actor, self.zone = p, z
        s.stats = Counter()
        s.pile = lambda q,r: self.order[:] if (q,r) == (p,z) else []
        s.uid = lambda q,r,i: s.pile(q,r)[i]
        s.e = lambda k,q,r: len(s.pile(q,r))
        s.card = self.names.get
        s.up = lambda q,i: 1
        s.next, s.cursor = 1, 2
        s.asked = [dict(end=2),dict(end=3)]
        s.want = [["DuelStart",0,0,0,0],["ChainStep",p*257,3,0,5],
                  ["CardMove",0,slot(p,z,2),slot(p,HAND,2,up=False),100]]
        s.arrivals = SimpleNamespace(by_row={2:(7,p,z,100)})
        s.seat = SimpleNamespace(stays={u:(i,p,z,self.names[u]) for u,i in zip(self.order,(2,4,7))})
        self.options = [(100,24+p,z),(100,44+p,z)]
        return s

    def test_distinguish_each_copy_across_piles_and_seats(self):
        for p in (0,1):
            for z in (GRAVE,OUT):
                s = self.scene(p,z)
                for earlier in (0,1):
                    self.assertEqual(s.copies(self.options,[earlier]),[1])
                s.arrivals.by_row[2] = s.seat.stays[24+p]
                self.assertEqual(s.copies(self.options,[1]),[0])
                s.want[2][1] = 1 << 24
                s.want[2][3] = slot(p,OUT if z == GRAVE else GRAVE)
                self.assertEqual(s.copies(self.options,[1]),[0])
                self.assertEqual(s.stats["copy bound to its public departure"],4)

    def test_permuted_menu_returns_the_verified_physical_slot(self):
        s = self.scene(1)
        self.options = [(100,45,GRAVE,(1,GRAVE,2)),(100,25,GRAVE,(1,GRAVE,0))]
        self.assertEqual(s.copies(self.options,[1]),[0])
        self.options[0] = (100,45,GRAVE,(1,GRAVE,-1))
        self.assertIsNone(self.proof(s))

    def proof(self,s):
        return piles.departing_copy(s,self.actor,self.zone,100,self.order,self.options,[0,1])

    def test_no_older_or_conflicting_move_replaces_the_choice(self):
        for mutate in (lambda s: s.arrivals.by_row.clear(),
                       lambda s: s.seat.stays.pop(44),
                       lambda s: s.seat.stays.update({24:s.seat.stays[44]}),
                       lambda s: s.asked[1].update(end=2),
                       lambda s: s.want[2].__setitem__(0,"CardHappen"),
                       lambda s: s.want[2].__setitem__(4,0),
                       lambda s: s.want[2].__setitem__(2,slot(1,GRAVE,2)),
                       lambda s: s.want[2].__setitem__(2,slot(0,GRAVE,0)),
                       lambda s: s.want[2].__setitem__(3,slot(0,GRAVE,1)),
                       lambda s: self.options.append(self.options[1]),
                       lambda s: self.names.update({44:999}),
                       lambda s: setattr(s,"uid",lambda *args:25),
                       lambda s: setattr(s,"e",lambda *args:4)):
            s = self.scene()
            mutate(s)
            self.assertIsNone(self.proof(s))
        s = self.scene(1,OUT)
        s.up = lambda q,i:0
        self.assertIsNone(self.proof(s))
        s = self.scene(1,OUT)
        s.want[2][2] = slot(1,OUT,2,up=False)
        self.assertIsNone(self.proof(s))

    def test_simultaneous_copy_costs_do_not_steal_one_anothers_rows(self):
        s = self.scene()
        s.want.append(["CardMove",0,slot(0,GRAVE,1),slot(0,HAND,3,up=False),100])
        s.asked[1]["end"] += 1
        self.assertIsNone(self.proof(s))

    def test_delayed_exit_after_a_display_in_the_same_link(self):
        s = self.scene(1)
        s.want.extend([["CardLockon",1,HAND | 2 << 8,2,100],
                       ["CardMove",0,slot(1,GRAVE,1),slot(1,HAND,3,up=False),100]])
        s.asked[1]["end"] += 2
        s.arrivals.by_row[4] = s.seat.stays[25]
        self.assertIsNone(self.proof(s))
        s.want[3] = ["ChainEnd",257,3,1,5]
        self.assertEqual(self.proof(s),1)

    def test_a_copy_from_the_other_owner_is_not_the_departing_card(self):
        s = self.scene(0)
        self.order[-1] = 45
        self.names[45] = 100
        s.seat.stays[45] = s.seat.stays.pop(44)
        self.options[-1] = (100,45,GRAVE)
        self.assertIsNone(self.proof(s))

    def test_a_selected_member_cannot_be_picked_again_from_the_pile(self):
        s = self.scene(0)
        s.stack = [SimpleNamespace(cursor=2,why="WaitInput 8 35",n=1,
                    ways=[[("DuelComDoCommand",0,GRAVE,3,12)]], offer=[])]
        self.assertIsNone(self.proof(s))
        s.stack = [SimpleNamespace(cursor=2,why="RunList 0 7",n=1,
                    ways=[[("DuelListSetCardExData",1,1)]], offer=[24,44])]
        self.assertIsNone(self.proof(s))
        s.stack[0].ways = [[("DuelListSetCardExData",0,1), ("DuelListSetCardExData",1,2),
                             ("DuelListSetIndex",2)]]
        self.assertIsNone(self.proof(s))
        s.stack[0].ways = [[("DuelListSetCardExData",1,0)]]
        self.assertEqual(self.proof(s),1)
