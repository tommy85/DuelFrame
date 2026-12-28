"""A submitted choice is immutable when the private engine used a different copy."""
from types import SimpleNamespace
import unittest

from duelframe.shadow.piles import GRAVE, OUT, target_receipt


class TargetReceipt(unittest.TestCase):
    def setUp(self):
        self.calls = [("DuelListSetCardExData",1,1),("DuelListSetIndex",1)]
        self.labels = {7:(2,1,GRAVE,100),9:(3,1,GRAVE,100)}
        self.menu = [[100,6,GRAVE,0],[100,7,GRAVE,0],[100,9,GRAVE,0]]
        self.s = SimpleNamespace(waiting=("RunList",0,6,0,0),me=0,next=0,cursor=0,asked=[dict(end=1)],
            want=[["CardLockon",1,GRAVE | 1 << 8,0,0]],seat=SimpleNamespace(stays=self.labels),
            arrivals=SimpleNamespace(by_row={0:self.labels[9]}),items=lambda:self.menu,
            pile=lambda p,z:[7,9],card=lambda u:100,
            e=SimpleNamespace(basic=lambda p,z,i:[100],list=lambda:dict(multi=0,min=1,max=1)))

    def test_only_the_private_index_changes(self):
        saved = list(self.calls)
        self.assertEqual(target_receipt(self.s,self.calls),[("DuelListSetCardExData",2,1),("DuelListSetIndex",2)])
        self.assertEqual(self.calls,saved)
        self.assertEqual(self.s.want,[["CardLockon",1,GRAVE | 1 << 8,0,0]])

    def test_conflicting_receipt_prompt_or_identity_does_not_rebind(self):
        s = self.s
        for collection,k,bad in ((s.want[0],1,0),(s.want[0],2,GRAVE),(s.want[0],3,1),(s.want[0],4,101),
                (s.asked[0],"end",0),(self.menu[1],2,OUT),(self.menu[1],1,6),(self.menu[2],0,101),
                (self.menu[2],3,3),(self.menu[0],1,9),(self.labels,7,self.labels[9])):
            with self.subTest(index=k,value=bad):
                old, collection[k] = collection[k],bad
                self.assertIs(target_receipt(s,self.calls),self.calls)
                collection[k] = old
        s.e.basic = lambda p,z,i:[100+i]
        self.assertIs(target_receipt(s,self.calls),self.calls)
        s.e.basic = lambda p,z,i:[100]
        s.waiting = ("RunList",1,6,0,1)
        self.assertIs(target_receipt(s,self.calls),self.calls)

    def test_hidden_card_never_uses_another_cards_receipt(self):
        s = self.s
        s.want[0][2] = OUT | 1 << 8
        for uid in (7,9):
            n,p,z,card = self.labels[uid]
            self.labels[uid] = n,p,OUT,card
        s.arrivals.by_row[0] = self.labels[9]
        self.menu[1][2] = self.menu[2][2] = OUT
        for hidden in (0,1):
            s.up = lambda p,i:i != hidden
            self.assertIs(target_receipt(s,self.calls),self.calls)

    def test_the_last_argument_of_a_multi_selection_is_a_count(self):
        for menu in (dict(multi=1,min=1,max=1),dict(multi=0,min=0,max=1),
                     dict(multi=0,min=1,max=2),dict(min=1,max=1)):
            self.s.e.list = lambda:menu
            self.assertIs(target_receipt(self.s,self.calls),self.calls)
