"""The effect kept for a different card to copy is not a second activation."""
from unittest import TestCase

from tools.mf_runtime_md_effects import numbered, single_description


class Prototype(TestCase):
    script = """function s.initial_effect(c)
\tlocal e1=Effect.CreateEffect(c)
\te1:SetDescription(aux.Stringid(id,0))
\te1:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)
\tc:RegisterEffect(e1)
\tif not s.shared_callback and not c:IsStatus(STATUS_COPYING_EFFECT) then
\t\ts.shared_callback=e1:Clone()
\tend
end
"""

    def mapping(self, script):
        return single_description(script, numbered(script))

    def test_guarded_copy_preserves_only_registration(self):
        for owner in ("s", "c123456"):
            script = self.script.replace("s.",owner+".")
            original = script[:script.index("\tif not")] + f"\t{owner}.shared_callback=e1\nend\n"
            self.assertEqual(self.mapping(script), {11: 0})
            self.assertEqual(self.mapping(original), self.mapping(script))

    def test_ambiguous_copies_still_disable_single_description(self):
        for a,b in (
            ("e1:Clone()", "e2:Clone()"),
            ("s.shared_callback=e1", "s.other=e1"),
            ("not c:IsStatus", "c:IsStatus"),
            ("e1:Clone()", "e1:Clone()\n\t\tc:RegisterEffect(s.shared_callback)"),
            ("c:RegisterEffect(e1)", "c:RegisterEffect(e1)\n\tlocal second=e1:Clone()"),
            ("end\nend", "end\n\tc:RegisterEffect(s.shared_callback)\nend"),
            ("local e1=Effect.CreateEffect(c)", "local e1=getEffect(c)"),
        ):
            with self.subTest(change=b):
                self.assertEqual(self.mapping(self.script.replace(a,b)), {})
        for extra in ("e1=other", "Effect.SetDescription(e1,aux.Stringid(id,1))",
                      "local e2=e1:Clone ()\n\tCard.RegisterEffect(c,e2)", "local alias=e1",
                      "e1:SetTarget(selectTarget(c))", "e1:SetCode(123);e1=other"):
            script = self.script.replace("c:RegisterEffect(e1)", extra + "\n\tc:RegisterEffect(e1)")
            self.assertEqual(self.mapping(script), {}, extra)
        read = "function s.operation(e)\n\treturn s.shared_callback\nend\n"
        self.assertEqual(self.mapping(self.script + read), {})

    def test_inactive_templates_are_not_registrations(self):
        for delimiter in ("", "=", "=="):
            script = f"--[{delimiter}[\n{self.script}]{delimiter}]\n"
            self.assertEqual(self.mapping(script), {})
