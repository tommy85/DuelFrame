"""Extra Deck confirmations, link scope and shuffle visibility."""

import struct
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from duelframe import Cards
from duelframe.md.view import EXTRA_DECK
from duelframe.room import wire
from duelframe.room.ask import Question
from duelframe.room.field import Card, Field
from duelframe.room.tell import Teller
from duelframe.room.seat import Seat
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

    def test_partial_extra_displays_reuse_ordinals_not_the_first_copy(self):
        for owner_view in (0,1):
            for first in (0,1):
                t,group = self.link(owner_view,mode=None,first=first)
                pile = t.field.pile(1,EXTRA_DECK)
                a,b = group[0],group[2]
                pile[:] = [Card(c if owner_view else 0,8) for c in (b,a,a)]
                def display(pairs):
                    t.rows = [["CardLockon",1,EXTRA_DECK | i<<8,2,mid] for i,mid in pairs]
                    t.CardLockon(0,*t.rows[0][1:])
                    self.assertEqual(t.out[-1][:4],bytes([31,first,0,len(pairs)]))
                    values = list(struct.iter_unpack("<I3B",t.out[-1][4:]))
                    self.assertEqual(len(set(x[-1] for x in values)),len(values))
                    for code,p,z,i in values:
                        self.assertEqual((p,z,pile[i].code),(1-first,wire.EXTRA,code))
                    return values
                one,two = display([(0,4386),(1,4386)])
                self.assertEqual(display([(1,4386),(0,4386)]),[two,one])
                reused,fresh = display([(1,4386),(2,11263)])
                self.assertEqual(reused,two)
                self.assertEqual(fresh[0],b)
                self.assertEqual(len({one[-1],two[-1],fresh[-1]}),3)
                if not owner_view:
                    q = Question.__new__(Question)
                    q.tell,q.me,q.messages=t,first,[]
                    held=[]
                    calls = [q.unplaced(dict(candidate_pile=[1,14]),code,n,held)
                             for n,code in enumerate([a,b])]
                    self.assertEqual([x[2] for x in calls],[two[-1],fresh[-1]])
                    q.confirm([(a,*calls[0]),(b,*calls[1])])
                    self.assertFalse(q.messages)
                    q.confirm([(a,*calls[0])])
                    self.assertFalse(q.messages)
                    q.confirm([(*one,8)])
                    self.assertEqual(q.messages[0][0],wire.CONFIRM_CARDS)
                # A special summon from the exposed pair must use the second copy.
                move=["CardMove",3<<16,29,16388,4386]
                t.rows=[move]
                t.CardMove(0,*move[1:])
                last=next(m for m in reversed(t.out) if m[0]==wire.MOVE)
                self.assertEqual((last[5],last[6],last[7]),(1-first,wire.EXTRA,two[-1]))
                self.assertFalse(t.field.extra_shown[1])
                self.assertFalse(t.confirmed_extra(1))

    def test_no_previous_group_across_a_different_link_or_shuffle(self):
        t,group = self.link(0,mode=None)
        t.rows = [["CardLockon",1,14,2,4386],["CardLockon",1,270,2,4386]]
        t.CardLockon(0,*t.rows[0][1:])
        pile=t.field.pile(1,14)
        self.assertEqual(t.confirmed_extra(1),tuple(pile[:2]))
        self.assertFalse(t.confirmed_extra(0))
        pile.reverse()
        self.assertFalse(t.confirmed_extra(1))
        pile.reverse()
        with patch.object(t,"resolving",3):
            self.assertFalse(t.confirmed_extra(1))
        with patch.object(t,"disabled",{2}):
            self.assertFalse(t.confirmed_extra(1))
        t.ChainEnd(2,0,8,2,18196)
        self.assertFalse(t.confirmed_extra(1))
        self.assertEqual(len(t.field.extra_shown[1]),2)
        t.shuffle_extra(1)
        self.assertFalse(t.field.extra_shown[1])
        self.assertTrue(all(not c.code for c in pile))

    def test_extra_ordinal_conflicts_cannot_partly_reveal_a_group(self):
        f=Field(0)
        pile=f.pile(1,14)
        pile.extend((Card(7),Card(),Card(9,wire.OPEN)))
        for pairs in ([(0,7),(0,7)],[(0,7),(1,7),(2,7)],[(3,7)],[(0,0)]):
            with self.assertRaises(ValueError):
                f.confirm_extra(1,pairs)
            self.assertFalse(f.extra_shown[1])
            self.assertEqual([c.code for c in pile],[7,0,9])

    def test_an_open_extra_monster_cannot_supply_a_name_for_an_unknown_back(self):
        field = Field(0)
        pile = field.pile(0,EXTRA_DECK)
        pile.extend((Card(0,8),Card(31,wire.OPEN)))
        with self.assertRaisesRegex(ValueError,"face"):
            field.confirm_extra(0,[(0,31)])
        self.assertEqual([x.code for x in pile],[0,31])
        self.assertFalse(field.extra_shown[0])
        self.assertEqual(field.confirm_extra(0,[(0,32),(1,31)]),pile)
        field=Field(0)
        pile=field.pile(0,EXTRA_DECK)
        pile.extend((Card(0,8),Card(31,wire.OPEN)))
        self.assertEqual(field.confirm_extra(0,[(0,31),(1,32)]),pile[::-1])
        self.assertEqual([c.code for c in pile],[32,31])

    def test_main_deck_pendulum_confirmation_uses_the_published_copy(self):
        for first in (0, 1):
            for side in (0, 1):
                t, _ = self.link(side, mode=None, first=first)
                t.resolving = t.applied_link = t.running_link = None
                t.out = []
                code = t.code(22522)
                pile = t.field.pile(1, EXTRA_DECK)
                face = Card(code, wire.OPEN, extra_stay=57)
                pile.append(face)
                before = [x.code for x in pile]
                t.rows = [["CardLockon", 1, 14, 2, 22522]]
                t.CardLockon(0, *t.rows[0][1:])
                self.assertEqual([x.code for x in pile], before)
                self.assertIs(t.field.extra_shown[1][0], face)
                self.assertEqual(struct.unpack("<I3B", t.out[-1][4:]), (code, 1-first, wire.EXTRA, 3))

    def immediate_banish(self, me=0, first=0):
        t,group = self.link(me,mode=None,first=first)
        t.rows = [["CardLockon",1,14,2,4386],["CardMove",0,29|128|16384,35|16384,4386],
                  ["ChainEnd",0,8,2,18196]]
        t.CardLockon(0,*t.rows[0][1:])
        return t,group

    def test_disclosed_top_banish_uses_the_object_the_seat_saw(self):
        for me in (0,1):
            for first in (0,1):
                t,group = self.immediate_banish(me,first)
                pile = t.field.pile(1,EXTRA_DECK)
                shown = pile[0]
                t.CardMove(1,*t.rows[1][1:])
                self.assertIs(t.field.pile(1,17)[0],shown)
                self.assertEqual([c.code for c in pile],[me*code for code in group[1:]])
                self.assertEqual(t.out[-2][8:11],t.out[-1][5:8])
                self.assertEqual(t.out[-1][5:9],bytes((1-first,wire.EXTRA,0,8)))
                if not me:
                    # A later reveal can name either remaining unknown back.
                    t.rows = [["CardLockon",1,14,2,7734],["CardLockon",1,270,2,11263]]
                    t.CardLockon(0,*t.rows[0][1:])
                    self.assertEqual([c.code for c in pile],group[1:])

    def test_top_banish_needs_the_same_live_link_and_closed_pile(self):
        for why in ("link","disabled","actor","source","destination","public","name","shuffle","gap"):
            with self.subTest(why=why):
                t,group = self.immediate_banish()
                if why == "link": t.rows[-1][3] += 1
                if why == "actor": t.rows[-1][1] = 257
                if why == "disabled": t.disabled.add(2)
                if why == "source": t.rows[1][2] -= 64
                if why == "destination": t.rows[1][3] ^= 1
                if why == "public": t.field.pile(1,EXTRA_DECK)[-1].position = wire.OPEN
                if why == "name": t.rows[0][4] = 7734
                if why == "shuffle": t.shuffle_extra(1)
                if why == "gap": t.rows.insert(1,["Idle",0,0,0,0])
                self.assertIsNone(t.disclosed_banish(len(t.rows)-2,1,group[0]))

    def test_new_unnamed_extra_highlight_clears_placement(self):
        for mixed in (False, True):
            t, _ = self.link(0, mode=None)
            t.rows = [["CardLockon", 1, 14, 2, 4386]]
            t.CardLockon(0, *t.rows[0][1:])
            self.assertIsNotNone(t.extra_placing)
            t.rows = [["CardLockon", 1, 14, 2, 0]]
            if mixed:
                t.field.pile(1, 13).append(Card())
                t.rows.insert(0, ["CardLockon", 1, 13, 2, 4386])
            t.CardLockon(0, *t.rows[0][1:])
            self.assertIsNone(t.extra_placing)

    def test_main_deck_pendulum_never_names_a_hidden_back(self):
        t, _ = self.link(0, mode=None)
        t.rows = [["CardLockon", 1, 14, 2, 22522]]
        with self.assertRaisesRegex(ValueError, "face-up"):
            t.CardLockon(0, *t.rows[0][1:])
        self.assertFalse(t.field.extra_shown[1])
        self.assertFalse(any(x.code for x in t.field.pile(1, EXTRA_DECK)))

    def test_mixed_confirmation_cannot_turn_a_pendulum_into_a_hidden_copy(self):
        for mode in (None, "selected"):
            for zone, location in ((13, wire.HAND), (15, wire.DECK)):
                for reverse in (False, True):
                    for n in (0, 1, 2):
                        t, _ = self.link(0, mode=mode)
                        t.out = []
                        other = t.field.pile(1, zone)
                        other.append(Card())
                        code = t.code(22522)
                        pile = t.field.pile(1, EXTRA_DECK)
                        pile.extend(Card(code, wire.OPEN) for _ in range(n))
                        t.rows = [["CardLockon", 1, 14, 2, 22522], ["CardLockon", 1, zone, 2, 4386]]
                        expected = [(code, 1, wire.EXTRA, 3), (t.code(4386), 1, location, 0)]
                        if reverse:
                            t.rows.reverse()
                            expected.reverse()
                        if n == 1:
                            t.CardLockon(0, *t.rows[0][1:])
                            self.assertEqual(t.out[0][0], wire.CONFIRM_CARDS)
                            self.assertEqual(list(struct.iter_unpack("<I3B", t.out[0][4:])), expected)
                            self.assertFalse(t.confirmed_extra(1))
                            self.assertIsNone(t.extra_placing)
                        else:
                            with self.assertRaises(ValueError):
                                t.CardLockon(0, *t.rows[0][1:])
                            self.assertFalse(t.out)
                            self.assertFalse(other[0].code)
                        self.assertFalse(any(x.code for x in pile[:3]))

    def test_extra_deck_pendulum_still_needs_evidence_for_the_face(self):
        t, _ = self.link(0, mode=None)
        for kind in (0x40, 0x2000, 0x800000):
            mid = next(mid for mid,code in self.cards.md.items()
                       if t.kind(code) & kind and t.kind(code) & 0x1000000)
            pile = t.field.pile(1, EXTRA_DECK)
            pile[:] = [Card(), Card(t.code(mid), wire.OPEN)]
            t.rows = [["CardLockon", 1, 14, 2, mid]]
            with self.assertRaisesRegex(ValueError, "face"):
                t.CardLockon(0, *t.rows[0][1:])
            self.assertFalse(t.field.extra_shown[1])
            self.assertEqual(pile[0].code, 0)

    def test_owner_activation_cost_assigns_two_different_copies(self):
        t,group = self.link(1,mode=None)
        t.resolving = t.applied_link = t.running_link = None
        pile=t.field.pile(1,EXTRA_DECK)
        pile[2].code=group[0]
        t.rows = [["CardLockon",1,14,2,4386],["CardLockon",1,270,2,4386]]
        t.CardLockon(0,*t.rows[0][1:])
        rows=list(struct.iter_unpack("<I3B",t.out[-1][4:]))
        self.assertEqual([x[-1] for x in rows],[0,2])
        self.assertFalse(t.confirmed_extra(1))

    def test_a_duplicate_choice_binds_only_on_its_actual_submission(self):
        for how in ("sent","wrong","manual","missing","different link","picked","cancel"):
            with self.subTest(how=how):
                t,group = self.link(0,mode=None)
                pile=t.field.pile(1,EXTRA_DECK)
                for x in pile:x.code=group[0]
                t.field.extra_shown[1][0]=pile[0]  # not one of the two candidates
                t.rows = [["CardLockon",1,270,2,4386],["CardLockon",1,526,2,4386]]
                t.CardLockon(0,*t.rows[0][1:])
                second=pile[2]
                q=Question.__new__(Question)
                q.tell,q.me,q.messages,q.places=t,0,[],{}
                q.frame=dict(context=[0],aux=[0]*256,msg=15)
                q.ops,q.finish,q.leave=[0,1,2],None,2
                q.convert=SimpleNamespace(going=False,limit=False)
                q.now=SimpleNamespace(pendulum=False,data=dict(selection=dict(min=1,max=1)),
                                      semantic=[(15,0,group[0],None,None,"list",(i,)) for i in range(2)])
                q.listing=lambda rows:[(group[0],1,wire.EXTRA,i,8) for i in (1,2)]
                q.ordered=lambda rows,cards:(rows,cards)
                q.hint=lambda:0
                q.read=q.cards()
                seat=Seat(self.cards,[])
                seat.teller=t
                seat.open=seat.stand()
                seat.said=dict(seq=18,frame=dict(choices=[dict(api="list")]*2+[dict(api="pass")]))
                seat.asked=q
                def take(k):
                    seat.given=18,k
                    return k
                seat.take=take
                index=seat.answered(bytes([1,1]) if how!="cancel" else b"\xff"*4)
                self.assertIsNone(t.extra_choice)
                self.assertEqual(index,2 if how=="cancel" else 1)
                ack=dict(name="Picked" if how=="picked" else "Submitted",request=18,
                         choice=0 if how=="wrong" else index)
                if how=="different link":t.ChainEnd(2,0,8,2,18196)
                seat.seq=19
                events=[] if how=="missing" else [dict(name="ManualInput")] if how=="manual" else [ack]
                seat.settle(events)
                self.assertIsNone(seat.extra_request)
                if how=="sent":
                    self.assertIs(t.extra_choice,second)
                    move=["CardMove",3<<16,29,16388,4386]
                    t.rows=[move]
                    t.CardMove(0,*move[1:])
                    self.assertIs(t.field.on(0,2),second)
                    self.assertNotIn(second,pile)
                else:
                    self.assertIsNone(t.extra_choice)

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
