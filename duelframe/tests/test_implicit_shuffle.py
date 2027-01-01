"""Automatic shuffles are sent after the operation returns, before the link closes."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from duelframe.room import tell, wire
from duelframe.room.field import Card, Field
from duelframe.room.seat import Seat
from tools.mf_runtime_room_asks import implicit_shuffle


class ShuffleTiming(unittest.TestCase):
    def setUp(self):
        self.t = t = tell.Teller(SimpleNamespace(art={}, md={}))
        t.field = Field(1)
        t.resolving = t.applied_link = 1
        t.running_link = (0, 7, 70)
        t.chain_cards = {1: (*t.running_link, 12)}
        self.metadata = {"implicit_shuffle": {"70": [2]}}
        self.moves = [["CardMove", 0, 30, 34, 21], ["CardMove", 0, 31, 35, 0]]
        self.events = [["DeckShuffle", p, 0, 0, 0] for p in (0, 1)]
        self.shuffles = [wire.say(wire.SHUFFLE_DECK, "B", i) for i in (0, 1)]
        for p in (0, 1):
            t.field.pile(p, tell.DECK).append(Card())

    def hear(self, rows, final=False):
        t = self.t
        with (patch.object(tell, "scripts", return_value=self.metadata),
              patch.object(tell, "lookup", return_value=({"cards": {"70": {"12": 2}}},)),
              patch.object(t, "CardMove", side_effect=lambda *args: t.say(wire.MOVE)),
              patch.object(t, "early"), patch.object(t, "refresh")):
            return t.hear([(r, None) for r in rows], t.told, {}, {"my_player": 0}, final=final)

    def test_both_shuffles_wait_across_prompts_then_use_core_seat_order(self):
        self.assertEqual(self.hear(self.moves + self.events), [wire.say(wire.MOVE)] * 2)
        self.assertEqual(self.hear([]), [])
        self.assertEqual(self.hear([["CardMove", 3 << 16, 16544, 16384, 8],
                                    ["ChainEnd", 0, 7, 1, 8]]),
                         [wire.say(wire.MOVE), *self.shuffles, wire.say(wire.CHAIN_SOLVED, "B", 1),
                          wire.say(wire.CHAIN_END)])
        self.assertEqual(self.hear([], final=True), [])

    def test_one_owner_and_an_intervening_deck_action(self):
        for p in (0, 1):
            self.assertEqual(self.hear([self.moves[p], self.events[p]]), [wire.say(wire.MOVE)])
            self.assertEqual(self.hear([["CardMove", 9 << 16, 30, 26, 4]]),
                             [self.shuffles[1-p], wire.say(wire.MOVE)])
        self.hear(self.moves + self.events)
        self.assertEqual(self.hear([], final=True), self.shuffles)

    def test_deck_disclosure_later_in_a_mixed_group(self):
        self.hear(self.moves + self.events)
        self.t.field.pile(0, tell.GRAVE).append(Card(8))
        self.t.cards.md.update({8: 8, 9: 9})
        out = self.hear([["CardLockon", 0, tell.GRAVE, 2, 8], ["CardLockon", 0, tell.DECK, 2, 9]])
        self.assertEqual(out[:-1], self.shuffles)
        self.assertEqual(out[-1][0], wire.CONFIRM_CARDS)

    def test_end_without_closing_rows_consumes_only_pending_shuffles(self):
        self.hear(self.moves + self.events)
        self.t.board.update(turn=2, phase=2)
        s = Seat.__new__(Seat)
        s.teller, s.waiting, s.unasked = self.t, [], []
        board = dict(turn=2, turn_player=1, phase=5)
        out = s.final_messages(dict(frame=dict(board=board)), dict(result="Win", finish=4))
        self.assertEqual(out[:-2], self.shuffles)
        self.assertEqual([m[0] for m in out[-2:]], [wire.NEW_PHASE, wire.WIN])
        self.assertEqual(self.t.take_deck_shuffles(), [])

    def test_no_reordering_on_open_top_or_ambiguous_link(self):
        for p in (0, 1):
            x = self.t.field.pile(p, tell.DECK)[0]
            x.code = 7
            self.assertEqual(self.hear(self.moves + self.events)[2:], self.shuffles[::-1])
            self.assertEqual(x.code, 0)
            with patch.object(x, "position", wire.OPEN):
                self.assertEqual(self.hear(self.moves + self.events)[2:], self.shuffles[::-1])
        with patch.object(self.t, "conversion_version", 8):
            self.assertEqual(self.hear(self.moves + self.events)[2:], self.shuffles[::-1])
        for key, value in (("disabled", {1}), ("negated", {1}), ("applied_link", None),
                           ("chain_cards", {1: (0, 7, 70, 13)}), ("running_link", (0, 8, 70))):
            with patch.object(self.t, key, value):
                self.assertEqual(self.hear(self.moves + self.events)[2:], self.shuffles[::-1])
        self.assertEqual(self.hear(self.moves[:1] + self.events)[1:], self.shuffles[::-1])
        self.assertEqual(self.hear(self.moves + self.events * 2)[2:], self.shuffles[::-1] * 2)
        self.moves[0][3] |= 1 << 14
        self.assertEqual(self.hear(self.moves + self.events)[2:], self.shuffles[::-1])
        self.moves[0][3] = 34
        self.metadata.clear()
        self.assertEqual(self.hear(self.moves + self.events)[2:], self.shuffles[::-1])


class OperationMetadata(unittest.TestCase):
    def test_only_unambiguous_deck_removals_without_manual_shuffling(self):
        src = """function s.initial_effect(c)
 local e=Effect.CreateEffect(c)
 e:SetDescription(aux.Stringid(id,2))
 e:SetType(EFFECT_TYPE_ACTIVATE)
 e:SetOperation(s.resolve)
 c:RegisterEffect(e)
end
function s.resolve(e,tp)
 local group=Duel.GetMatchingGroup(Card.IsType,tp,LOCATION_DECK,0,nil,TYPE_MONSTER)
 Duel.Remove(group,POS_FACEDOWN,REASON_EFFECT)
end"""
        for code in (123, 54321):
            self.assertEqual(implicit_shuffle(code, src), [2])
        for before, after in (("LOCATION_DECK", "LOCATION_HAND"), ("POS_FACEDOWN", "POS_FACEUP"),
                              ("Duel.Remove", "Duel.ShuffleDeck(tp)\n Duel.Remove"),
                              ("Duel.Remove", "other(tp)\n Duel.Remove"),
                              ("Duel.Remove", "other{tp}\n Duel.Remove"),
                              ("Duel.Remove", "helpers[1](tp)\n Duel.Remove"),
                              ("Duel.Remove", "group=other\n Duel.Remove"),
                              ("Duel.Remove", "group,other=other,nil\n Duel.Remove"),
                              ("Duel.Remove", "group:Clear()\n Duel.Remove"),
                              ("Duel.Remove", "Duel.Draw(tp,1,REASON_EFFECT)\n Duel.Remove"),
                              ("Remove(group", "Remove(other"), ("Stringid(id", "Stringid(oid")):
            self.assertEqual(implicit_shuffle(123, src.replace(before, after)), [], after)
        self.assertEqual(implicit_shuffle(123, src + "\nfunction s.resolve()\nend"), [])
        self.assertEqual(implicit_shuffle(123, src.replace("s.resolve(e,tp)", "s.resolve(e,tp) other(tp)")), [])
        inner = src[:-3] + " if tp==1 then\nend\n other(tp)\nend"
        self.assertEqual(implicit_shuffle(123, inner), [])
        self.assertEqual(implicit_shuffle(123, inner.replace("other(tp)", "")), [2])
