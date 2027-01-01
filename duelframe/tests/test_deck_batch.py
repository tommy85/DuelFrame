"""A sorted native batch keeps the exact MD card backs, even for copies."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from duelframe.room import tell, wire
from duelframe.room.field import Card, Field
from duelframe.room.seat import PublicMove
from duelframe.room.selection import DeckSelector
from tools.mf_runtime_room_asks import deck_order


class DeckBatch(unittest.TestCase):
    def setup_group(self, me):
        stats = {7: (17, 0, 0, 7), 8: (17, 0, 0, 4), 9: (17, 0, 0, 4)}
        t = tell.Teller(SimpleNamespace(md={k:k for k in stats}, art={}, stats=stats))
        t.me, t.field, t.out, t.slots, t.facts = me, Field(me), [], {}, {}
        t.field.pile(me, tell.DECK).extend(Card(position=8) for _ in range(6))
        t.rows = []
        for i, code in enumerate([7, 8, 7, 9]):
            r = PublicMove(["CardMove", 0, 30+me, 34+me+(i<<6), code])
            r.back_arrival = 17+i
            t.rows.append(r)
        t.rows.append(["DeckShuffle", me, 0, 0, 0])
        t.implicit_deck_shuffle = lambda k: [me] if k == 4 else []
        return t

    def test_selector_order_and_removing_the_second_duplicate(self):
        for p in (0, 1):
            t = self.setup_group(p)
            rows = [list(r) for r in t.rows]
            self.assertTrue(DeckSelector.exits(t, 0))
            self.assertEqual(t.rows, rows)
            self.assertEqual(t.skip, 4)
            self.assertEqual([int.from_bytes(x[1:5],"little") for x in t.out], [9,8,7,7])
            pile = t.field.pile(p, tell.BANISHED)
            self.assertEqual([x.back for x in pile], [20,18,17,19])
            t.moved, t.board, t.facts = [], dict(cards=[]), dict(pile_names=[])
            t.lie(p, tell.BANISHED, [7,8,7,9], set(range(4)))
            t.pile_identities()
            self.assertEqual([t.slots[p,tell.BANISHED,i][2] for i in range(4)], [2,1,3,0])
            self.assertEqual([x.back for x in t.observed_order(p,tell.BANISHED)], [17,18,19,20])
            departure = PublicMove(["CardMove",0,34+p+(2<<6),30+p,7])
            departure.back = 19
            t.rows = [departure]
            t.CardMove(0, *departure[1:])
            self.assertEqual(t.out[-1][5:9], bytes([0,wire.REMOVED,3,wire.CLOSED]))
            self.assertEqual([x.back for x in pile], [20,18,17])
            self.assertEqual([x.back for x in t.observed_order(p,tell.BANISHED)], [17,18,20])

    def test_unconfirmed_group_is_never_partially_sorted(self):
        for attr in ({"back_arrival":0}, {"back_arrival":17}):
            t = self.setup_group(0)
            with patch.dict(vars(t.rows[1]), attr):
                self.assertFalse(DeckSelector.exits(t, 0))
                self.assertEqual(t.out, [])
        for i, value in ((2,31), (3,34), (4,0)):
            t = self.setup_group(0)
            t.rows[1][i] = value
            self.assertFalse(DeckSelector.exits(t, 0))
            self.assertEqual(len(t.field.pile(0,tell.DECK)), 6)
        t = self.setup_group(0)
        t.implicit_deck_shuffle = lambda k: []
        self.assertFalse(DeckSelector.exits(t, 0))
        t.me = 1
        self.assertFalse(DeckSelector.exits(t, 0))

    def test_turn_change_is_not_a_card_choice(self):
        history = DeckSelector(0, {"7":"target", "8":"unchanged", "9":"batch"})
        t = self.setup_group(0)
        def activate(p, code, target=False):
            t.pending_link = (p,7,code,11)
            t.rows = [["CardLockon",p,16,0,0]] if target else []
            t.rows.append(["ChainSet",p*257,7,1,code])
            history.observe(t, len(t.rows)-1)
        activate(1,8)
        self.assertEqual(history.player,0)
        activate(1,7,True)
        self.assertEqual(history.player,1)
        activate(0,9)
        self.assertFalse(history.batch)
        activate(0,7,True)
        activate(0,9)
        self.assertTrue(history.batch)
        activate(0,7)
        self.assertIsNone(history.player)
        activate(0,7,True)
        activate(1,99)
        self.assertIsNone(history.player)

    def test_the_other_deck_requires_contiguous_anonymous_exits(self):
        for mode in ("valid","duplicate","identified","missing"):
            t = self.setup_group(0)
            del t.implicit_deck_shuffle
            t.resolving = t.applied_link = 1
            t.running_link = (0,7,9)
            t.chain_cards[1] = (0,7,9,11)
            t.field.pile(1,tell.DECK).extend(Card() for _ in range(3))
            t.rows[4:4] = [["CardMove",0,31,35,0],["CardMove",0,31,99,0]]
            t.rows.append(["DeckShuffle",1,0,0,0])
            if mode == "duplicate":
                t.rows[5][3] = 35
            elif mode == "identified":
                t.rows[5][4] = 9
            elif mode == "missing":
                t.rows.pop()
            with (patch.object(tell,"lookup",return_value=({"cards":{"9":{"11":0}}},)),
                  patch.object(tell,"scripts",return_value={"implicit_shuffle":{"9":[0]}})):
                self.assertEqual(DeckSelector.exits(t, 0), mode=="valid", mode)
                self.assertEqual(len(t.out), 4 if mode=="valid" else 0)

    def test_hand_limit_discard_invalidates_the_previous_selector(self):
        history = DeckSelector(0, {"8":"unchanged"})
        t = self.setup_group(0)
        t.rows = [["CardMove", 10<<16, 27, 16417, 9]]
        t.resolving = t.applied_link = 1
        t.running_link = (1, 7, 8)
        history.observe(t, 0)
        self.assertEqual(history.player, 0)
        t.resolving, t.running_link = 0, None
        history.observe(t, 0)
        self.assertIsNone(history.player)


class DeckScripts(unittest.TestCase):
    def test_unknown_selections_and_helpers_break_the_proof(self):
        src = """function s.initial_effect(c)
 local e=Effect.CreateEffect(c)
 e:SetType(EFFECT_TYPE_ACTIVATE)
 e:SetOperation(s.draw)
 c:RegisterEffect(e)
end
function s.draw(e,tp)
 Duel.Draw(tp,1,REASON_EFFECT)
end"""
        self.assertEqual(deck_order(7,src,[]), "unchanged")
        for act in ("Duel.SelectMatchingCard","Duel.RevealSelectDeckSequence","other","Duel.DiscardHand"):
            self.assertIsNone(deck_order(7,src.replace("Duel.Draw",act),[]))
        target = src.replace(" c:RegisterEffect", " e:SetTarget(s.target)\n c:RegisterEffect")
        target += "\nfunction s.target(e,tp)\n Duel.SelectTarget(tp,nil,tp,LOCATION_MZONE,0,1,1,nil)\nend"
        self.assertEqual(deck_order(7,target,[]), "target")
        returned = target.replace("Duel.Draw(tp,1,REASON_EFFECT)",
                                  "local tc=Duel.GetFirstTarget()\n Duel.SendtoHand(tc,nil,REASON_EFFECT)")
        self.assertEqual(deck_order(7,returned,[]),"target")
        explicit = returned.replace(" Duel.SendtoHand(tc,nil,REASON_EFFECT)",
                                    " Duel.SendtoHand(tc,nil,REASON_EFFECT)\n Duel.ConfirmCards(1-tp,tc)")
        self.assertIsNone(deck_order(7,explicit,[]))
        for change in ("tp=1-tp", "local tp=1", "tp,n=1,2", "s.other(e,tp)"):
            self.assertIsNone(deck_order(7,target.replace(" Duel.Select", " "+change+"\n Duel.Select"),[]))
        self.assertIsNone(deck_order(7,target.replace("target(e,tp)", "target(tp,e)"),[]))
