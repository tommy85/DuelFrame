"""The public material index changes after each Xyz detachment."""
import unittest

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
