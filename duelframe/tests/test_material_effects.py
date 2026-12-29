"""Two activations from one Xyz host are two native commands."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from duelframe import Cards
from duelframe.md.view import ACTIVATE, Converter, tables
from duelframe.room import wire
from duelframe.room.ask import Question, follow
from duelframe.room.field import Field, Card
from duelframe.room.tell import Teller
from duelframe.shadow import engine


class MaterialEffects(unittest.TestCase):
    def setUp(self):
        self.host, self.giver = 18005, 18012
        self.words = [10 << 16 | self.host, 1 << 16 | self.giver]
        s = self.s = engine.Seat.__new__(engine.Seat)
        s.me, s.subject = 1, Mock(return_value=85)
        s.visible = {85: dict(player=1, locate=2, index=0, face_up=True, overlay=2, card_id=self.host)}
        s.under = {11: 18481, 71: self.giver}
        s.e = Mock(side_effect=lambda op, p, z, i: [85, 11, 71][i])
        self.group = s.e.list.return_value = dict(min=1, max=1, multi=False,
            items=[[self.host, 85, 2, self.words[0], 1, 0], [self.giver, 71, 2, self.words[1], 1, 0]])

    def test_only_face_up_materials_of_the_same_host_supply_text(self):
        args = [1, 2, 0, 3]
        self.assertEqual(self.s.material_effects(args), self.words)
        for col, bad in ((0, 123), (1, 44), (2, 7), (3, self.words[0]), (4, 0x8001)):
            row = self.group["items"][1]
            prev = row[col]
            row[col] = bad
            self.assertEqual(self.s.material_effects(args), [])
            row[col] = prev
        self.s.under.pop(71)
        self.assertEqual(self.s.material_effects(args), [])

    def test_preselected_commands_bind_to_text_even_if_list_reorders(self):
        cards = Cards.load()
        t = Teller(cards)
        t.me, t.field = 1, Field(0)
        host, giver = t.code(self.host), t.code(self.giver)
        t.field.put(Card(host), 1, 2, 1)
        q = Question.__new__(Question)
        q.tell, q.convert = t, Converter(cards, *tables())
        q.convert.window, q.convert.acting = False, host
        q.now = SimpleNamespace(semantic=[[11, 8, host, [1, 2, 0]]], seen=[0])
        q.aux, q.actions = [[0] * 7], [dict(api="command")]
        field = dict(at=[1, 2], under=[18481, self.giver], effects=[self.giver])
        q.facts = dict(texts=[[0]], opens={"0": self.words}, field=[field])
        lines = q.lines(0)
        self.assertEqual([v for v, _ in lines], [host * 16, giver * 16 + 1])
        q.ops = [ACTIVATE]
        for words in (self.words, self.words[::-1]):
            with self.subTest(words=words):
                q.facts["opens"]["0"] = words
                self.assertEqual(q.commands(ACTIVATE), [(0, *row) for row in q.lines(0)])
        q.facts["opens"]["0"] = self.words
        rows = [dict(api="list", card_id=w & 0xffff, text_id=w, args=[i],
                     candidate_slot=[1, 2, 0] if i else None) for i, w in enumerate(self.words[::-1])]
        self.assertEqual(q.convert.said(rows[1], {}), (cards.idx(host), 2))
        semantic = [(wire.SELECT_OPTION, 0, c, None, None, "list", (i,)) for i, c in enumerate((giver, host))]
        current = SimpleNamespace(data=dict(prompt="RunList", subtype=39, me=1, actions=rows, selection=None),
                                  semantic=semantic)
        self.assertEqual([follow(s[0], current, False) for _, s in lines], [1, 0])
        for slot in ([0, 2, 0], [1, 3, 0], None):
            rows[1]["candidate_slot"] = slot
            self.assertIsNone(follow(lines[1][1][0], current, False))
        rows[1]["candidate_slot"] = [1, 2, 0]
        for damaged in ([], semantic[:-1], [[wire.SELECT_CHAIN]] * 2, semantic[::-1]):
            current.semantic = damaged
            self.assertIsNone(follow(lines[0][1][0], current, False))
        for args in ([0], [2], [True], [1, 2], []):
            rows[1]["args"] = args
            current.semantic = [semantic[0], (*semantic[1][:6], tuple(args))]
            self.assertIsNone(follow(lines[0][1][0], current, False))
        rows[1]["args"] = [1]
        current.semantic = semantic
        rows[0] = rows[1]
        self.assertIsNone(follow(lines[0][1][0], current, False))
        field["effects"] = []
        self.assertIsNone(q.material_lines(host, [1, 2, 0], self.words))
