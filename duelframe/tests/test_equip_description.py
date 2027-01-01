"""Keep the equip activation separate from the effect it grants or later uses."""

from unittest import TestCase

from tools.mf_runtime_md_effects import plain, unlabelled_equip


class EquipDescription(TestCase):
    library = """function Auxiliary.AddEquipSpellEffect(c,a,b,f,g)
    local equip=Effect.CreateEffect(c)
    equip:SetCategory(CATEGORY_EQUIP)
    equip:SetType(EFFECT_TYPE_ACTIVATE)
    c:RegisterEffect(equip)
end"""
    card = """function s.initial_effect(c)
    aux.AddEquipSpellEffect(c,true,true,Card.IsFaceup,nil)
    local later=Effect.CreateEffect(c)
    later:SetDescription(aux.Stringid(id,0))
    later:SetType(EFFECT_TYPE_IGNITION)
    later:SetRange(LOCATION_SZONE)
    c:RegisterEffect(later)
end"""

    def test_standard_equip_does_not_inherit_the_ignition_text(self):
        verified = unlabelled_equip(self.library)
        self.assertTrue(plain(self.card, verified))
        self.assertTrue(plain(self.card.replace("aux.AddEquip", "Auxiliary.AddEquip"), verified))
        self.assertFalse(plain(self.card, False))

    def test_require_evidence_of_unlabelled_activation_in_the_utility_library(self):
        for change in ("equip:SetDescription(aux.Stringid(id,2))\n    c:RegisterEffect(equip)", "",
                       "equip:SetDescription(90)", "c:RegisterEffect(other)"):
            with self.subTest(change=change):
                verified = unlabelled_equip(self.library.replace("c:RegisterEffect(equip)", change))
                self.assertFalse(plain(self.card, verified))

    def test_require_the_right_namespace(self):
        self.assertFalse(unlabelled_equip(self.library.replace("Auxiliary.", "Other.")))
        self.assertFalse(unlabelled_equip("--[[\n" + self.library + "\n]]"))
        self.assertFalse(unlabelled_equip(self.library + "\n" + self.library))

    def test_do_not_reclassify_custom_activations_or_comment_examples(self):
        verified = unlabelled_equip(self.library)
        for script in (self.card.replace("aux.AddEquip", "local e =\n    aux.AddEquip").replace(
                           "local later", "e:SetDescription(aux.Stringid(id,2))\n    local later"),
                       "--[=[\n" + self.card + "\n]=]",
                       "local aux = Other\n" + self.card,
                       self.card.replace("nil)", "nil)\n    -- label it\n    :SetDescription(92)"),
                       self.card.replace("aux.AddEquip", "-- aux.AddEquip"),
                       self.card.replace("aux.AddEquip", "local e=aux.AddEquip"),
                       self.card.replace("nil)", "nil,true)"),
                       self.card.replace("EFFECT_TYPE_IGNITION", "EFFECT_TYPE_ACTIVATE")):
            with self.subTest(script=script):
                self.assertFalse(plain(script, verified))
