"""Suppress only an attack option the script could not have asked."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from duelframe.room import tell, wire
from duelframe.room.field import Card, Field
from tools.mf_runtime_room_asks import other_target


class OtherTarget(unittest.TestCase):
    def setUp(self):
        t = self.t = tell.Teller(SimpleNamespace(md={81: 201}, art={}, codes=[0, 201]))
        t.me, t.field, t.phase = 1, Field(0), wire.PHASES[3]
        t.field.zones[1, wire.MZONE, 2] = Card(8)
        t.out = []
        t.BattleAttack(0, 2<<8 | 1, 0, 7, 0)
        t.pending_link = 0, 7, 201, 11
        t.rows = [["CardHappen", 16398, 81, 11<<16, 81],
                  ["RunDialog", 0, 4, 81, 0], ["ChainSet", 0, 7, 1, 81]]
        t.made = [None, (1, 2), None]
        self.metadata = {"other_target": {"201": 0}}

    def announced(self):
        self.t.out = []
        with patch.object(tell, "scripts", return_value=self.metadata):
            self.t.RunDialog(1, *self.t.rows[1][1:])
        return self.t.out

    def test_even_an_unidentified_third_monster_preserves_the_hint(self):
        self.assertEqual(self.announced(), [])
        t = self.t
        other = Card()
        t.field.zones[0, wire.MZONE, 4] = other
        expected = [wire.say(wire.HINT, "2BI", wire.CHOSEN, 0, 201*16)]
        self.assertEqual(self.announced(), expected)
        t.BattleAttack(0, 2<<8 | 1, 0, 4, 0)
        self.assertEqual(self.announced(), [])
        t.field.zones[0, wire.MZONE, 3] = Card()
        self.assertEqual(self.announced(), expected)

    def test_unfinished_or_missing_attack_cannot_reuse_an_old_pair(self):
        for attacker, target in ((2,-1), (0,7), (2,0)):
            self.t.BattleAttack(0, 2<<8 | 1, 0, 7, 0)
            self.assertEqual(self.announced(), [])
            self.t.BattleAttack(0, attacker<<8 | 1, 0, target, 0)
            self.assertTrue(self.announced())
        self.t.field.zones[1, wire.MZONE, 4] = Card()
        self.t.BattleAttack(0, 2<<8 | 1, 1, 4, 0)
        self.assertTrue(self.announced())

    def test_high_bits_are_the_option_text_not_part_of_the_card_number(self):
        self.metadata["other_target"]["201"] = 3
        self.t.rows[1][3] = 6<<16 | 81
        self.t.made[1] = (1, 5)
        self.assertEqual(self.announced(), [])
        self.t.made[1] = (1, 6)
        self.assertTrue(self.announced())

    def test_missing_or_conflicting_evidence_keeps_the_hint(self):
        t = self.t
        for key, val in (("phase", wire.PHASES[2]), ("conversion_version", 9),
                         ("struck", True), ("pending_link", None), ("fight", ()),
                         ("resolving", 1), ("rows", t.rows[:2])):
            with patch.object(t, key, val):
                self.assertTrue(self.announced(), key)
        with patch.dict(self.metadata, {}, clear=True):
            self.assertTrue(self.announced())
        with patch.dict(self.metadata["other_target"], {"201": 1}):
            self.assertTrue(self.announced())
        for i, j in ((0,1), (0,3), (2,2), (2,3), (2,4)):
            t.rows[i][j] ^= 1
            self.assertTrue(self.announced(), (i,j))
            t.rows[i][j] ^= 1

    def test_only_exclusion_of_both_battling_monsters_is_proven(self):
        src = """function s.initial_effect(c)
 local e=Effect.CreateEffect(c)
 e:SetType(EFFECT_TYPE_ACTIVATE)
 e:SetCode(EVENT_ATTACK_ANNOUNCE)
 e:SetTarget(s.check)
 c:RegisterEffect(e)
end
function s.check(e,tp,eg,ep,ev,re,r,rp,chk)
 if chk==0 then return true end
 local x,y=Duel.GetBattleMonster(1)
 local pair=Group.FromCards(x,y)
 local result=0
 local present=Duel.IsExistingTarget(nil,tp,LOCATION_MZONE,LOCATION_MZONE,1,pair)
 if present then
  result=Duel.SelectOption(tp,aux.Stringid(id,3),aux.Stringid(id,5))
 end
end"""
        self.assertEqual(other_target(201, src), 3)
        for a,b in (("x,y)", "x,x)"), ("1,pair", "1,nil"), ("if present", "if not present"),
                    ("result=0", "result=1"), ("id,3", "id,5"), ("LOCATION_MZONE", "LOCATION_HAND"),
                    ("EVENT_ATTACK_ANNOUNCE", "EVENT_FREE_CHAIN"), ("1,pair", "2,pair")):
            self.assertIsNone(other_target(201, src.replace(a,b)), a)
