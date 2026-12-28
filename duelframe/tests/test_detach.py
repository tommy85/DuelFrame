"""The public material index changes after each Xyz detachment."""
import unittest
from types import SimpleNamespace

from duelframe.shadow.shadow import Shadow


class Detachment(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        self.pile = [100, 11, 12, 13]
        s.pile = lambda p, z: self.pile if (p, z) == (1, 0) else []
        s.next = s.cursor = 0
        s.asked = [dict(end=3)]
        s.want = [["CardMove", 1 << 24, 1 | depth << 6, 33, name]
                  for depth, name in [(2, 8), (2, 9), (1, 7)]]
        self.items = [[7, 11, 0], [8, 12, 0], [9, 13, 0]]

    def test_repeated_depth_is_a_new_material_in_the_same_list(self):
        self.assertEqual(self.s.detached_materials(self.items, 3), [1, 2, 0])
        self.assertEqual(self.pile, [100, 11, 12, 13])
        self.assertEqual(self.s.detached_materials(self.items[::-1], 3), [1, 0, 2])
        self.items[2][0] = self.s.want[1][4] = 8
        self.assertEqual(self.s.detached_materials(self.items, 3), [1, 2, 0])

    def test_no_binding_past_the_prompt_or_from_other_objects(self):
        for field, wrong in ((0, "CardSwap"), (1, 0), (2, 1), (2, 193), (2, 131),
                             (3, 65), (4, 0), (4, 7)):
            old, self.s.want[1][field] = self.s.want[1][field], wrong
            self.assertIsNone(self.s.detached_materials(self.items, 3))
            self.s.want[1][field] = old
        self.assertIsNone(self.s.detached_materials(self.items + [self.items[1]], 3))
        self.assertIsNone(self.s.detached_materials(self.items[:2], 3))
        self.s.asked[0]["end"] = 2
        self.assertIsNone(self.s.detached_materials(self.items, 3))

    def test_variable_cost_has_its_own_count_and_precedes_the_targets(self):
        s = self.s
        s.him, s.cursor = 1,1
        s.public = SimpleNamespace(activating=dict(player=1,zone=0,uid=100,card=70,effect=13),
                                   said=dict(text=386,mix=[]),locked=[],resolving=None,chain=[])
        s.card = lambda u:{100:70,11:7,12:8,13:9}[u]
        s.e = lambda *args:1
        s.want = [["CardHappen",16385,70,13<<16,70],
                  ["CardMove",1<<24,16449,16417,7],
                  ["CardMove",1<<24,16513,16481,9],
                  ["CardLockon",0,1,0,0],["CardLockon",0,4,0,0],
                  ["ChainSet",257,0,1,70]]
        s.asked[0]["end"] = 6
        self.assertEqual(s.variable_detach(self.items,1,2),[0,2])
        self.assertEqual(s.variable_detach(self.items[::-1],1,3),[2,0])
        self.assertIsNone(s.variable_detach(self.items,1,1))
        s.next = 1
        s.asked.insert(0,dict(end=1))
        self.assertIsNone(s.variable_detach(self.items,1,2))
        s.asked[0]["end"] = 0
        s.e = lambda *args:0
        self.assertIsNone(s.variable_detach(self.items,1,2))
        s.e = lambda *args:1
        s.next = 0
        s.asked.pop(0)
        for dest in (16417,16480,16483):
            s.want[2][3] = dest
            self.assertIsNone(s.variable_detach(self.items,1,2))
        s.want[2][3] = 16481
        for i,j in ((0,2),(0,3),(1,1),(1,2),(1,4),(2,2),(2,3),(3,3),(5,4)):
            with self.subTest(row=i,field=j):
                s.want[i][j] ^= 2
                self.assertIsNone(s.variable_detach(self.items,1,2))
                s.want[i][j] ^= 2
        s.asked[0]["end"] = 5
        self.assertIsNone(s.variable_detach(self.items,1,2))
        del s.want[2]
        self.assertEqual(s.variable_detach(self.items,1,3),[0])
        self.assertIsNone(s.variable_detach(self.items,2,3))
        s.public.activating["uid"] = 101
        self.assertIsNone(s.variable_detach(self.items,1,3))
