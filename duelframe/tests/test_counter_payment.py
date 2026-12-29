"""Counter payments with delayed public removal events."""
import unittest
from types import SimpleNamespace

from duelframe.shadow.rules import Rules


class CounterPayment(unittest.TestCase):
    def setUp(self):
        self.s = Rules()
        self.s.him = 1
        self.s.next = self.s.cursor = 0
        self.s.public = SimpleNamespace(said=dict(text=1, mix=[[1, 284], [8, 3]]))
        self.slot = 1, 11, 0
        self.there = {self.slot: self.slot, (1, 7, 0): (1, 7, 0)}
        self.pay = ["ManaSet", 1 | 11 << 8, -1, 70, 0]
        self.rows = [["BattleRun", 0, 0, 256, 0], self.pay, self.pay, self.pay]
        self.s.e = lambda key, *args: 3 if (key, *args) == ("DuelGetThisCardCounter", 1, 11, 70) else 0

    def payment(self, rows, taken=(), *, end=None, there=None):
        self.s.want = rows
        self.s.asked = [dict(end=len(rows) if end is None else end)]
        return self.s.counter_payment(self.there if there is None else there, taken)

    def test_same_legal_card_for_every_announced_unit(self):
        for rows in (self.rows, self.rows[1:]):
            for n in range(3):
                self.assertEqual(self.payment(rows, [self.slot] * n), self.slot)
            self.assertIsNone(self.payment(rows, [self.slot] * 3))

    def test_never_reads_past_the_next_question_and_has_no_fixed_row_limit(self):
        self.assertEqual(self.payment([*self.rows, self.pay], end=4), self.slot)
        self.assertIsNone(self.payment([*self.rows, self.pay]))
        self.s.public.said["mix"][1][1] = 81
        self.s.e = lambda *args: 81
        self.assertEqual(self.payment([self.pay]*81), self.slot)
        self.assertIsNone(self.payment([self.pay]*82))

    def test_battle_damage_then_several_counter_sources(self):
        other = (1,7,0)
        extra = ["ManaSet",1 | 7 << 8,-1,70,0]
        rows = [["BattleRun",0,900,1024,0], ["LifeDamage",1,-900,257,0], ["LifeDamage",1,-900,256,0],
                extra,extra,self.pay]
        self.s.e = lambda key, p, z, kind: {7:2,11:4}[z]
        self.assertEqual(self.payment(rows),other)
        self.assertEqual(self.payment(rows,[other]),other)
        self.assertEqual(self.payment(rows,[other,other],there={self.slot:self.slot}),self.slot)
        self.assertEqual(self.payment([extra,self.pay,extra],[self.slot,other]),other)
        self.assertIsNone(self.payment([extra,self.pay,extra],[other,self.slot]))
        self.assertIsNone(self.payment(rows,there={other:other}))
        self.assertIsNone(self.payment(rows,end=5))
        self.assertIsNone(self.payment(rows,end=2))
        self.assertIsNone(self.payment(rows[:3]+[extra]*3))
        for index,field,value in ((0,2,0),(1,1,0),(1,3,513),(2,2,-1000),(2,3,257),(4,1,7<<8),(4,3,21)):
            changed = [list(x) for x in rows]
            changed[index][field] = value
            self.assertIsNone(self.payment(changed))

    def test_first_seat_damage_uses_the_reverse_prompt_history(self):
        s = self.s
        s.him = 0
        one, two = (0,7,0), (0,11,0)
        rows = [["BattleRun",900,0,1024,0], ["LifeDamage",0,-900,257,0], ["LifeDamage",0,-900,256,0]]
        rows.extend(["ManaSet",z << 8,-1,70,0] for z in (7,11,11))
        s.e = lambda key,p,z,kind: {7:0,11:1}[z]
        s.stack = [SimpleNamespace(why="counter",cursor=0,n=1,ways=[[("DuelComDoCommand",*slot,12)]])
                   for slot in (one,two)]
        self.assertEqual(self.payment(rows,s.picked("counter"),there={two:two}),two)
        s.stack.reverse()
        self.assertIsNone(self.payment(rows,s.picked("counter"),there={two:two}))

    def test_requires_complete_matching_evidence(self):
        for replacement in (["ChainRun", 1, 3, 1, 0], ["ManaSet", 1 | 7 << 8, -1, 70, 0],
                            ["ManaSet", 1 | 11 << 8, 1, 70, 0], ["ManaSet", 1 | 11 << 8, -1, 16, 0]):
            self.assertIsNone(self.payment([*self.rows[:-1], replacement]))
        self.assertIsNone(self.payment(self.rows, there={}))
        self.assertIsNone(self.payment(self.rows, [(1, 7, 0)]))
        self.assertIsNone(self.payment(self.rows[:-1]))
        self.assertIsNone(self.payment(self.rows, end=3))
        self.s.e = lambda *args: 2
        self.assertIsNone(self.payment(self.rows))
        self.s.public.said = None
        self.assertIsNone(self.payment(self.rows, [self.slot]))
