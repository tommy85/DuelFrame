"""A position dialog can refer to the other seat's face-down monster."""
import unittest

from duelframe.shadow.shadow import Shadow


class PublicFlipPosition(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.me, s.him, s.next, s.cursor = 0, 1, 0, 0
        s.asked = [dict(end=1)]
        s.e = lambda *args:0
        s.uid = lambda p,z,i:20 if (p,z,i)==(0,2,0) else 21
        s.card = lambda u:101
        s.want = [["CardFlipTurn",49156,1,0,101]]

    def test_face_up_and_position_are_independent(self):
        for position in (16388,49156):
            self.s.want[0][1] = position
            self.assertEqual(self.s.flip_position(20),position)

    def test_current_defense_flip_wins_over_a_later_same_printing_in_attack(self):
        s = self.s
        s.whose = lambda n:20 if n == 0 else 24
        s.want.append(["CardMove",3 << 16,30,16390,101])
        s.asked[0]["end"] = 2
        for kind, result in enumerate((1,1,0,1)):
            s.waiting = ("RunDialog",10,247,kind << 16 | 20,1)
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",result)]])

    def test_require_this_prompt_matching_hidden_object_and_actual_flip(self):
        s = self.s
        self.assertIsNone(s.flip_position(21))
        for index,value in ((0,"CardMove"),(1,32772),(1,49157),(1,49158),(2,0),(3,4),(4,102)):
            with self.subTest(index=index,value=value):
                old,s.want[0][index] = s.want[0][index],value
                self.assertIsNone(s.flip_position(20))
                s.want[0][index] = old
        s.asked[0]["end"] = 0
        self.assertIsNone(s.flip_position(20))
        s.asked[0]["end"] = 1
        s.e = lambda *args:1
        self.assertIsNone(s.flip_position(20))
