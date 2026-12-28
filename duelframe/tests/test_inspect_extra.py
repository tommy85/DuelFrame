"""Extra Deck confirmations, link scope and shuffle visibility."""

import struct
import unittest
from unittest.mock import patch

from duelframe import Cards
from duelframe.md.view import EXTRA_DECK
from duelframe.room import wire
from duelframe.room.ask import Question
from duelframe.room.field import Card, Field
from duelframe.room.tell import Teller
from duelframe.traits import INSPECT_EXTRA


class Inspections(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = Cards.load()

    def link(self, me, mode="immediate", first=0, disabled=False):
        t = Teller(self.cards)
        t.field, t.me, t.out = Field(first), me, []
        group = [t.code(k) for k in (4386, 7734, 11263)]
        self.assertTrue(all(group))
        t.field.pile(1, EXTRA_DECK).extend(Card(c if me else 0, 8) for c in group)
        actor = t.code(18196)
        trait = patch.dict(INSPECT_EXTRA, {actor: {12: mode}})
        trait.start()
        self.addCleanup(trait.stop)
        t.chain_cards[2] = (0, 8, actor, 12)
        t.ChainRun(0, 0, 8, 2, 18196)
        if disabled:
            t.disabled.add(2)
        t.ChainStep(0, 0, 8, 0, 18196)
        return t, group

    def test_same_group_owner_sees_cards_viewer_only_zeroes_after_shuffle(self):
        for me in (0, 1):
            for first in (0, 1):
                t, group = self.link(me, first=first)
                if not me:
                    self.assertEqual([m[0] for m in t.out], [wire.CHAIN_SOLVING])
                    question = Question.__new__(Question)
                    question.tell, question.me, question.messages = t, first, t.out
                    question.confirm([(c, 1-first, wire.EXTRA, i, 8) for i, c in enumerate(group)])
                self.assertEqual(t.out[1][:4], bytes([31, first, 1, 3]))
                self.assertEqual(list(struct.iter_unpack("<I3B", t.out[1][4:])),
                                 [(c, 1-first, wire.EXTRA, i) for i, c in enumerate(group)])
                pile = t.field.pile(1, EXTRA_DECK)
                pile.pop(1)
                t.ChainEnd(0, 0, 8, 2, 18196)
                self.assertEqual(t.out[2], wire.say(39, "2B2I", 1-first, 2, group[0]*me, group[2]*me))
                self.assertEqual(t.out[-1], wire.say(wire.CHAIN_SOLVED, "B", 2))
                self.assertEqual([x.code for x in pile], [group[0]*me, group[2]*me])
                self.assertIsNone(t.pending_shuffle)
                self.assertEqual(sum(m[0] == wire.UPDATE_DATA for m in t.out), me)

    def test_no_stale_link_or_disabled_effect_and_no_partial_guess(self):
        for owner in (0, 1):
            t, group = self.link(owner, disabled=True)
            self.assertFalse(t.reported_extra(1, dict(enumerate(group))))
            t.ChainEnd(0, 0, 8, 2, 18196)
            self.assertEqual([m[0] for m in t.out], [72, 73])
        t, group = self.link(0)
        self.assertFalse(t.reported_extra(1, {0: group[0]}))
        t.chain_cards[2] = (0, 8, t.code(18196), 11)
        self.assertIsNone(t.inspection(1))
        t.chain_cards[2] = (0, 8, t.code(18196), 12)
        t.running_link = (1, 8, t.code(18196))
        self.assertIsNone(t.inspection(1))

    def test_declined_optional_operation_never_shuffles(self):
        for mode in ("selected", "panel_move"):
            for taken in (False, True):
                t, group = self.link(1, mode)
                if mode == "panel_move":
                    t.extra_display = 2, 1, tuple(group)
                if taken:
                    t.extra_departure(1)
                    t.field.pile(1, EXTRA_DECK).pop()
                t.ChainEnd(0, 0, 8, 2, 18196)
                self.assertEqual(sum(m[0] == wire.SHUFFLE_EXTRA for m in t.out), int(taken))
                self.assertEqual(sum(m[0] == wire.CONFIRM_CARDS for m in t.out), int(taken and mode == "selected"))

    def test_no_current_hidden_identity_supplied_by_the_owner(self):
        t, _ = self.link(0, "selected")
        t.extra_departure(1)
        self.assertEqual(t.pending_shuffle, (2, 1))
        self.assertEqual([m[0] for m in t.out], [72])
        pile = t.field.pile(1, EXTRA_DECK)
        pile[2].position, pile[2].code = wire.OPEN, 1234
        t.shuffle_extra(1)
        self.assertEqual(t.out[-1], wire.say(39, "2B3I", 1, 3, 0, 0, 0))
        self.assertEqual([x.code for x in pile], [0, 0, 1234])

    def test_both_seats_agree_after_highlight_and_actual_departure(self):
        for mode in ("immediate", "panel_move", "selected"):
            for me in (0, 1):
                for first in (0, 1):
                    with self.subTest(mode=mode, me=me, first=first):
                        t, group = self.link(me, mode, first)
                        # A complete display can precede the command. Conditional
                        # owner acknowledgements can also lack this display.
                        shown = [["ListDisplay", 1, 14, 512+i, mid]
                                 for i, mid in enumerate((4386, 7734, 11263))]
                        highlight = ["CardLockon", 1, 14, 2, 4386]
                        move = ["CardMove", 0, 29, 16419, 4386]
                        t.rows = [*shown, highlight, move, ["ChainEnd", 0, 8, 2, 18196]]
                        if mode != "selected" or not me:
                            t.ListDisplay(0, *shown[0][1:])
                        t.CardLockon(3, *highlight[1:])
                        t.CardMove(4, *move[1:])
                        t.ChainEnd(5, 0, 8, 2, 18196)
                        self.assertEqual([m[0] for m in t.out if m[0] != wire.UPDATE_DATA],
                                         [72, 31, 50, 39, 73])
                        self.assertEqual(t.out[1][2:4], bytes([int(mode != "panel_move"), 3]))

    def test_selected_decline_is_not_a_shuffle_for_either_seat(self):
        for me in (0, 1):
            t, group = self.link(me, "selected")
            if not me:
                q = Question.__new__(Question)
                q.tell, q.me, q.messages = t, 0, t.out
                q.confirm([(c, 1, wire.EXTRA, i, 8) for i, c in enumerate(group)])
            t.ChainEnd(0, 0, 8, 2, 18196)
            self.assertFalse(any(msg[0] == wire.SHUFFLE_EXTRA for msg in t.out))

    def test_script_uses_the_same_group_and_a_reachable_shuffle(self):
        from tools.mf_runtime_md_traits import extra_inspections
        script = """function s.initial_effect(c)
 local e1=Effect.CreateEffect(c)
 e1:SetDescription(aux.Stringid(id,2))
 e1:SetType(EFFECT_TYPE_TRIGGER_O)
 e1:SetOperation(s.op)
end
function s.op(e,tp)
 local g=Duel.GetFieldGroup(tp,0,LOCATION_EXTRA)
 if #g==0 then return end
 Duel.ConfirmCards(tp,g,true)
 Duel.Remove(g,POS_FACEUP,REASON_EFFECT)
 Duel.ShuffleExtra(1-tp)
end"""
        effects = {"cards": {"33": {"13": 2}}}
        self.assertEqual(extra_inspections(script, 33, effects), {13: "immediate"})
        for edit in ("-- Duel.ShuffleExtra(1-tp)", 'print("Duel.ShuffleExtra(1-tp)")',
                     "if maybe then Duel.ShuffleExtra(1-tp) end", "Duel.ShuffleExtra(tp)"):
            self.assertEqual(extra_inspections(script.replace("Duel.ShuffleExtra(1-tp)", edit), 33, effects), {})
        for change in ("Duel.ConfirmCards(tp,x,true)", "g=g:Filter(check,nil)\n Duel.ConfirmCards(tp,g,true)"):
            self.assertEqual(extra_inspections(script.replace("Duel.ConfirmCards(tp,g,true)", change), 33, effects), {})
        self.assertEqual(extra_inspections(script, 33, {"cards":{"33":{"11":2, "12":2}}}), {})
        branch = "if other then Duel.Remove(another,POS_FACEUP,REASON_EFFECT) return end\n local g="
        self.assertEqual(extra_inspections(script.replace("local g=", branch), 33, effects), {})
        self.assertEqual(extra_inspections(script.replace("local g=", "Duel.Remove(c,0,0)\n local g="), 33, effects), {})
        for call in ("s.remove_one(tp)", "remove_one(tp)", "x:apply(tp)", "ops[k](tp)"):
            indirect = script.replace("local g=", f"if early then {call} end\n if not early then\n local g=")
            indirect = indirect.replace("if #g==0 then return end", "") + "\nend"
            self.assertEqual(extra_inspections(indirect, 33, effects), {})
        unrelated = script.replace(",g,true)", ",g)").replace("Duel.Remove(g,POS_FACEUP,REASON_EFFECT)", """
 local op=Duel.SelectOption(tp,1,2)
 if op==0 then Duel.Remove(g,POS_FACEUP,REASON_EFFECT) else Duel.SpecialSummon(g,0,tp,tp,0,0,1) end
 if condition then Duel.ShuffleExtra(1-tp) end
 if another then""").replace("Duel.ShuffleExtra(1-tp)\nend", "Duel.ShuffleExtra(1-tp) end\nend")
        self.assertEqual(extra_inspections(unrelated, 33, effects), {})
