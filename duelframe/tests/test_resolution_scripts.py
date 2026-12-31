"""Only an identifiable operation can bind two or more prompt windows."""
from unittest import TestCase

from tools.mf_runtime_room_asks import resolution_groups


SCRIPT = """local s,id,o=GetID()
function s.initial_effect(c)
    local choice=Effect.CreateEffect(c)
    choice:SetDescription(aux.Stringid(id,4))
    choice:SetType(EFFECT_TYPE_IGNITION)
    choice:SetRange(LOCATION_MZONE)
    choice:SetOperation(s.choose)
    c:RegisterEffect(choice)
end
function s.choose(e,tp,eg,ep,ev,re,r,rp)
    local pile=Duel.GetMatchingGroup(s.eligible,tp,LOCATION_DECK,0,nil)
    if Duel.RemoveOverlayCard(tp,1,0,3,3,REASON_EFFECT)~=0
        and pile:GetClassCount(Card.GetCode)>=2 then
        Duel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)
        local chosen=pile:SelectSubGroup(tp,aux.dncheck,false,2,2)
        if chosen then
            Duel.SendtoHand(chosen,nil,REASON_EFFECT)
            Duel.ConfirmCards(1-tp,chosen)
        end
    end
end
"""


class ResolutionScripts(TestCase):
    def test_literal_sizes_are_independent(self):
        self.assertEqual(resolution_groups(100,SCRIPT),[[4,506,2],[4,519,3]])
        quick = SCRIPT.split("    local pile")[0].replace("IGNITION","QUICK_O") + """
    if Duel.RemoveOverlayCard(tp,1,0,2,2,REASON_EFFECT)==0 then return end
end
"""
        self.assertEqual(resolution_groups(987,quick),[[4,519,2]])

    def test_unproved_source_or_detachment(self):
        for before,after in (("id,4","id,16"), ("1,0,3,3","1,0,1,3"), ("1,0,3,3","0,1,3,3"),
                             ("REASON_EFFECT","REASON_COST"), ("LOCATION_DECK","LOCATION_GRAVE"),
                             ("MZONE","SZONE"), ("SetOperation","SetTarget"),
                             ("RegisterEffect","Reset"), ("local pile","return\n    local pile"),
                             ("local pile","local tp=1-tp\n    local pile"),
                             ("local choice","if ok then\n    local choice"),
                             ("if Duel.Remove","-- if Duel.Remove")):
            with self.subTest(after=after):
                self.assertEqual(resolution_groups(100,SCRIPT.replace(before,after)),[])
        self.assertFalse(resolution_groups(100,SCRIPT+SCRIPT))
        self.assertFalse(resolution_groups(100,"--[["+SCRIPT+"]]"))
        guarded = SCRIPT.replace("function s.choose","if ok then\nfunction s.choose") + "end\n"
        self.assertFalse(resolution_groups(100,guarded))

    def test_rebound_registration_or_helper_is_not_proof(self):
        for line in ("local s=other","local c=other","local id=4","local x,Duel=1,other",
                     "local aux=other","s.choose,spare=s.other,s.choose","c,target=other,c",
                     "local temp=other choices,s.choose=x,y","local LOCATION_DECK=1"):
            with self.subTest(line=line):
                changed = SCRIPT.replace("local choice",line+"\n    local choice")
                self.assertEqual(resolution_groups(100,changed),[])
        for suffix in ("aux.dncheck=s.any","Duel.RemoveOverlayCard=s.other","function aux.dncheck()\nend"):
            with self.subTest(suffix=suffix):
                self.assertEqual(resolution_groups(100,SCRIPT+suffix),[])

    def test_search_must_be_fixed_distinct_and_sent_to_hand(self):
        for before,after in (("false,2,2","false,1,2"), ("false,2,2","true,2,2"),
                             ("aux.dncheck","s.test"), ("pile:Select","other:Select"),
                             ("Duel.ConfirmCards(1-tp,chosen)",""),("ConfirmCards(1-tp,chosen)","ConfirmCards(tp,chosen)"),
                             ("SendtoHand","SendtoGrave"), ("HINTMSG_ATOHAND","HINTMSG_REMOVE")):
            with self.subTest(after=after):
                self.assertEqual(resolution_groups(100,SCRIPT.replace(before,after)),[[4,519,3]])
