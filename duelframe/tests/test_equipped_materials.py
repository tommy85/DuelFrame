"""A resolving link ends before its entire Xyz material sequence."""

from unittest import TestCase

from duelframe import Cards
from duelframe.md.view import Converter, tables
from duelframe.room.field import Card, Field
from duelframe.room.tell import Teller


class EquippedMaterials(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = Cards.load()

    def setUp(self):
        v = self.convert = Converter(self.cards, *tables())
        v.runs = 39733924
        v.faces = {(0,z):v.card(cid) for z,cid in ((2,15004),(3,20477),(10,16424))}
        v.pose = {(0,2):1,(0,3):4,(0,10):5}
        v.equip_links = {(0,10):(0,2)}
        self.rows = [["CardMove",0,16388,16452,15004],["CardMove",6<<16,16404,17248,16424],
                     ["CardMove",0,49158,16516,20477],["CardMove",3<<16,28,16388,16425],
                     ["RunSpSummon",16388,0,0,16425],["CutinSuccess",0,0,0x805,16425]]

    def test_closes_before_the_first_material_even_when_it_leaves_the_host_zone(self):
        v = self.convert
        self.assertTrue(v.closes(self.rows,0))
        self.assertFalse(v.closes(self.rows,1))
        self.assertFalse(v.equipped_materials(self.rows,2))
        self.assertFalse(v.closes(self.rows,2))
        v.runs = 0
        self.assertFalse(v.closes(self.rows,0))

    def test_two_copies_share_a_printing_but_not_a_slot(self):
        v = self.convert
        v.runs = 97769122
        v.faces = {(1,z):v.card(mid) for z,mid in ((0,17040),(2,17039),(3,17039),(10,16424))}
        v.pose = {(1,0):1,(1,2):1,(1,3):1,(1,10):5}
        v.equip_links = {(1,10):(1,2)}
        log = [["CardMove",0,16385,16453,17040],["CardMove",0,16389,16517,17039],
               ["CardMove",6<<16,16405,17121,16424],["CardMove",0,16391,16581,17039],
               ["CardMove",3<<16,29,16389,10932],["RunSpSummon",16389,0,0,10932],
               ["CutinSuccess",1,0,0x805,10932]]
        self.assertTrue(v.closes(log,0))
        log[3][2] = log[1][2]
        self.assertFalse(v.closes(log,0))
        self.assertFalse(v.closes(log,1))
        self.assertFalse(v.closes(log,3))

    def test_no_crossing_an_unrelated_move_or_reused_source(self):
        v = self.convert
        for i,j in ((0,2),(0,3),(1,2),(1,3),(2,2),(2,3),(3,1),(3,2),(3,3),(4,1),(5,1),(5,3),(5,4)):
            self.rows[i][j] ^= 1
            self.assertFalse(v.closes(self.rows,0),(i,j))
            self.assertFalse(v.closes(self.rows,2),(i,j))
            self.rows[i][j] ^= 1
        for links in ({},{(0,10):(0,3)},{(0,10):(0,2),(0,7):(0,2)}):
            v.equip_links = links
            self.assertFalse(v.closes(self.rows,0))
            self.assertFalse(v.closes(self.rows,2))
        v.equip_links = {(0,10):(0,2)}
        v.faces[(0,10)] = 0
        self.assertFalse(v.closes(self.rows,0))

    def test_missing_host_never_detaches_a_monster_or_its_materials(self):
        t = Teller(self.cards)
        t.me,t.field,t.out = 0,Field(0),[]
        card,child = Card(123,1),Card(456,5)
        card.under.append(child)
        t.field.put(card,0,2,1)
        t.rows,t.skip = self.rows,1
        with self.assertRaisesRegex(ValueError,"missing Xyz host"):
            t.CardMove(0,*self.rows[0][1:])
        self.assertIs(t.field.on(0,2),card)
        self.assertEqual((card.code,card.under,t.out),(123,[child],[]))
        with self.assertRaisesRegex(ValueError,"distinct Xyz host"):
            t.under(card,card)
        self.assertIs(t.field.on(0,2),card)
        self.assertEqual(card.under,[child])
        self.assertFalse(t.out)
