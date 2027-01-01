"""A native fusion registration can inherit a system description or replace it."""
import unittest

from tools.mf_runtime_md_effects import effects, fusion_default, purposes, strings, system_descriptions


class FusionDescription(unittest.TestCase):
    library = """function FusionSpell.RegisterSummonEffect(c,opts)
 local action = FusionSpell.CreateSummonEffect(c,opts)
 Card.RegisterEffect(c, action)
 return action
end
function FusionSpell.CreateSummonEffect(c,opts)
 local action = Effect.CreateEffect(c)
 action:SetType(EFFECT_TYPE_ACTIVATE)
 action:SetDescription(1169) -- inherited system description
 return action
end"""
    card = """function s.initial_effect(c)
 local a=Effect.CreateEffect(c)
 a:SetType(EFFECT_TYPE_IGNITION)
 a:SetDescription(aux.Stringid(id,0))
 c:RegisterEffect(a)
 local b=FusionSpell.CreateSummonEffect(c,{
  fusfilter=s.filter
 })
 b:SetType(EFFECT_TYPE_QUICK_O)
 b:SetRange(LOCATION_MZONE)
 c:RegisterEffect(b)
end"""
    text = "①：自己主要阶段可以发动。从卡组抽一张卡。②：自己·对方的主要阶段才能发动。融合召唤。"

    def test_registered_line_follows_the_library_value(self):
        for value in (1169, 1170):
            default = fusion_default(self.library.replace("1169",str(value)))
            self.assertEqual(default,value)
            self.assertEqual(system_descriptions(self.card,self.text,{},default),{12:value})
            self.assertEqual(strings(self.card,self.text)[0], {11:0,12:None})
            bare = "function s.initial_effect(c)\n FusionSpell.RegisterSummonEffect(c)\nend"
            self.assertEqual(system_descriptions(bare,"①：融合召唤。",{},default),{11:value})

    def test_explicit_override_and_other_effect_keep_their_own_indices(self):
        card = self.card.replace(" b:SetType", " b:SetDescription(aux.Stringid(id,3))\n b:SetType")
        self.assertEqual(system_descriptions(card,self.text,{},1169),{})
        self.assertEqual(strings(card,self.text)[0],{11:0,12:3})
        self.assertEqual(effects(card)[1]["Range"],"LOCATION_MZONE")

    def test_same_effect_registered_for_two_trigger_events(self):
        clone = " local copy=b:Clone()\n copy:SetCode(EVENT_SPSUMMON_SUCCESS)\n c:RegisterEffect(copy)"
        card = self.card.replace(" c:RegisterEffect(b)", " b:SetCode(EVENT_SUMMON_SUCCESS)\n c:RegisterEffect(b)\n"+clone)
        self.assertEqual(system_descriptions(card,self.text,{},1169),{12:1169})
        named = card.replace(" b:SetType", " b:SetDescription(aux.Stringid(id,1))\n b:SetType")
        self.assertEqual(strings(named,self.text)[0],{11:0,12:1})
        self.assertEqual(system_descriptions(named,self.text,{},1169),{})
        self.assertEqual([x["string"] for x in effects(named)],[0,1,1])
        for invalid in (clone.replace("copy:SetCode","copy:SetDescription"),
                        clone + "\n local b=Effect.CreateEffect(c)\n adjust(copy)",
                        clone + "\n adjust(copy)", clone + "\n b=other"):
            self.assertEqual(system_descriptions(card.replace(clone,invalid),self.text,{},1169),{})

    def test_completed_setup_guard_and_later_local_do_not_replace_the_effect(self):
        setup = " if not s.ready then\n  s.ready=true\n end\n"
        card = self.card.replace(" local b=",setup+" local b=")
        later = (" local b=Effect.CreateEffect(c)\n b:SetType(EFFECT_TYPE_IGNITION)\n"
                 " b:SetDescription(aux.Stringid(id,2))\n c:RegisterEffect(b)")
        text = self.text+"③：可以发动。从卡组抽一张卡。"
        card = card.replace("\nend","\n"+later+"\nend")
        self.assertEqual(strings(card,text)[0],{11:0,12:None,13:2})
        self.assertEqual(system_descriptions(card,text,{},1169),{12:1169})
        for guard in (setup.replace("s.ready=true","return"),setup.replace(" end",""),
                      setup.replace("s.ready=true","if skip then return end")):
            self.assertFalse(any(x.get("fusion_helper") for x in effects(card.replace(setup,guard))))

    def test_unproven_default_is_not_emitted(self):
        for bad in (self.library.replace("return action","return another"),
                    self.library.replace("FusionSpell.","Other."),
                    "--[[\n"+self.library+"\n]]",self.library+"\n"+self.library,
                    self.library.replace("action:SetDescription", "other:SetDescription")):
            self.assertIsNone(fusion_default(bad))
        for bad in (self.card.replace("c:RegisterEffect(b)", ""),
                    self.card.replace(" c:RegisterEffect(b)", " b=other\n c:RegisterEffect(b)"),
                    "local FusionSpell=Other\n"+self.card):
            self.assertEqual(system_descriptions(bad,self.text,{},1169),{})
        self.assertEqual(system_descriptions(self.card,self.text+"③：可以发动。融合召唤。",{},1169),{})

    def test_assigned_registration_and_replaced_description(self):
        card = self.card.replace("CreateSummonEffect", "RegisterSummonEffect").replace(" c:RegisterEffect(b)", "")
        self.assertEqual(system_descriptions(card, self.text, {}, 1169), {12:1169})
        explicit = card.replace(" b:SetType", " b:SetDescription(aux.Stringid(id,1))\n b:SetType")
        self.assertEqual(strings(explicit,self.text)[0],{11:0,12:1})
        self.assertEqual(system_descriptions(explicit,self.text,{},1169),{})

    def test_unused_call_comments_and_unrecognized_overrides_do_not_enter_indexes(self):
        bare = "function s.initial_effect(c)\n FusionSpell.RegisterSummonEffect(c)"
        for bad in (self.card.replace("c:RegisterEffect(b)", ""),
                    self.card.replace(" local b=", " --[[\n local b=").replace("c:RegisterEffect(b)", "c:RegisterEffect(b)\n ]]"),
                    self.card.replace(" b:SetType", " Effect.SetDescription(b,aux.Stringid(id,3))\n b:SetType"),
                    bare + ":SetDescription(aux.Stringid(id,3))\nend",
                    bare + " -- changed\n :SetDescription(aux.Stringid(id,3))\nend"):
            self.assertFalse(any(x.get("fusion_helper") for x in effects(bad)),bad)
            self.assertNotIn(12,strings(bad,self.text)[0])
            self.assertEqual(system_descriptions(bad,self.text,{},1169),{})

    def test_aliases_and_conditional_registration_leave_the_result_open(self):
        for code in ("local alt=b\n alt:SetDescription(aux.Stringid(id,3))\n c:RegisterEffect(b)",
                     "b,other=other,b\n c:RegisterEffect(b)", "if false then c:RegisterEffect(b) end",
                     "if available then\n c:RegisterEffect(b)\n end", "other(b)\n c:RegisterEffect(b)"):
            card = self.card.replace("c:RegisterEffect(b)",code)
            self.assertFalse(any(x.get("fusion_helper") for x in effects(card)))
            self.assertEqual(system_descriptions(card,self.text,{},1169),{})

    def test_scripted_material_hints_survive_the_shared_constructor(self):
        hints = {"HINTMSG_SPSUMMON":509}
        operation = ("Duel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)\n"
                     "tc=fusion_targets:Select(tp,1,1,nil):GetFirst()\n"
                     "materials=Duel.SelectFusionMaterial(tp,tc,mg,nil,tp)")
        helpers = {"GetSummonOperation":operation}
        self.assertEqual(purposes(self.card,helpers,hints)["-"],[[],[509,511]])
        custom = self.card.replace(" b:SetType", " b:SetOperation(s.custom)\n b:SetType")
        self.assertNotIn([[],[509,511]],purposes(custom,helpers,hints).values())
