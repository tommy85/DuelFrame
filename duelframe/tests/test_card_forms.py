"""A shared name can denote different playable cards."""
from copy import deepcopy
import unittest

from duelframe import Cards
from tools.mf_runtime_card_forms import align


class CardForms(unittest.TestCase):
    def setUp(self):
        ordinary = [17,1,1,8,3000,2500]
        ritual = [129,1,1,8,3000,2500]
        self.data = dict(cards=[[10,*ritual],[11,*ordinary],[12,*ritual],[20,*ordinary],[30,*ritual]],
                         artworks=[[12,10]],md=[[1,10],[2,10],[3,10],[4,20],[5,30]],
                         md_artworks=[[3,1]])
        self.profile = {1:[4,0,8,1,0],2:[0,0,8,2,0],3:[4,0,8,1,1],
                        4:[0,0,8,4,0],5:[4,0,8,5,0]}
        self.aliases = {11:10,12:10}

    def test_resolve_distinct_kinds_but_keep_illustrations(self):
        before = deepcopy(self.data)
        result = align(self.data,self.profile,self.aliases)
        self.assertEqual(self.data,before)
        self.assertEqual(result["md"],[[1,10],[2,11],[3,10],[4,20],[5,30]])
        self.assertEqual(align(result,self.profile,self.aliases),result)
        cards = Cards(**result)
        self.assertNotEqual(cards.idx(cards.md[1]),cards.idx(cards.md[2]))
        self.assertEqual(cards.idx(cards.md[1]),cards.idx(cards.md[3]))

    def test_reject_missing_ambiguous_and_inconsistent_prints(self):
        for key,replacement in ((1,[4,0,8,2,1]),(3,[0,0,8,1,1]),(2,[0,0,4,2,0]),(5,[0,0,8,5,0]),
                                (4,[0,0,8,1,1]),(3,[4,0,4,1,0]),(3,[4,0,8,1,0]),(3,[4,1,8,1,1])):
            with self.assertRaises(ValueError):
                align(self.data,{**self.profile,key:replacement},self.aliases)
        with self.assertRaises(ValueError):
            align(self.data,self.profile,{})
        with self.assertRaises(ValueError):
            align(self.data,{},self.aliases)
        extra = deepcopy(self.data)
        extra["cards"].append([13,*self.data["cards"][1][1:]])
        with self.assertRaises(ValueError):
            align(extra,self.profile,self.aliases|{13:10})

    def test_reject_collision_with_an_independent_original(self):
        data = deepcopy(self.data)
        data["md"][3] = [4,11]
        with self.assertRaisesRegex(ValueError,"ambiguous"):
            align(data,self.profile,self.aliases)
