"""Restore the original script strings for conditional option menus."""
import struct
import unittest

import numpy as np

from duelframe import Cards
from duelframe.md.request import MENU_COLS, Reader, Unclear
from duelframe.md.view import Converter, tables
from duelframe.room import wire
from duelframe.room.ask import Question
from duelframe.room.tell import Teller


class ConditionalOptions(unittest.TestCase):
    def test_lua_indexed_groups_require_a_single_unconditional_stop(self):
        from tools.mf_runtime_md_traits import optional_lines, traits

        def entry(i):
            return f"ops[off]=aux.Stringid(id,{i})opval[off-1]={i}off=off+1"

        script = ("localoff=1localops={}localopval={}"
                  + "".join(f"ifb{i}then{entry(i)}end" for i in (1, 2)) + entry(3)
                  + "localop=Duel.SelectOption(tp,table.unpack(ops))ifopval[op]==1then")
        strings = ["Intro", "First", "Second", "什么都不做"]
        self.assertEqual(optional_lines(script, strings, 55), [1, 2, 3])
        for altered in (script.replace("id,2", "56,2"), script.replace("id,3", "id,1"),
                        script.replace("off-1]=2", "off-1]=3"), script.replace("b1then", "b2then"),
                        script.replace(entry(3), f"ifb3then{entry(3)}end"),
                        script + "Duel.SelectOption(tp,1,2)", script.replace("ops[off]", "other[off]")):
            self.assertIsNone(optional_lines(altered, strings, 55))
        self.assertIsNone(optional_lines(script, strings[:-1] + ["Different"], 55))
        self.assertEqual(traits(script, 55, strings, {}),
                         {"option_lines": {0: 1, 1: 2}, "options": {452: 3}})
        self.assertEqual(traits(script, 55, strings + ["自己卡组", "对方卡组"], {}),
                         {"options": {584: 4, 585: 5}})
        self.assertEqual(traits(script + "EVENT_PHASE+PHASE_END", 55, strings + ["给对方观看", "破坏"], {}),
                         {"options": {493: 4, 494: 5}})

    def test_apply_both_uses_the_named_script_line(self):
        cards = Cards.load()
        view = Converter(cards, *tables())
        tell, code = Teller(cards), 4582942
        offered = [view.line(code, 0), view.line(code, 1), view.general(code, 418)]
        self.assertEqual([tell.text(x) for x in offered], [code * 16 + k for k in (1, 2, 3)])
        self.assertIsNone(view.general(code, 452))

    def test_indexed_combination_requires_the_two_named_branches(self):
        from tools.mf_runtime_md_traits import optional_lines, traits

        def entry(i):
            return f"ops[off]=aux.Stringid(id,{i-1})opval[off-1]={i}off=off+1"

        extra = "andDuel.IsExistingMatchingCard(s.filter,tp,LOCATION_MZONE,0,2,nil)"
        script = ("localoff=1localops={}localopval={}"
                  + "".join(f"ifb{i}then{entry(i)}end" for i in (1, 2))
                  + f"ifb1andb2{extra}then{entry(3)}endifoff==1thenreturnend"
                  + "localop=Duel.SelectOption(tp,table.unpack(ops))ifopval[op]==1then")
        strings = ["First", "Second", "选择2方"]
        self.assertEqual(traits(script, 55, strings, {}),
                         {"option_lines": {0: 0, 1: 1}, "options": {418: 2}})
        self.assertEqual(optional_lines(script.replace(extra, ""), strings, 55), [0, 1, 2])
        for altered in (script.replace("andb2", "orb2"), script.replace("b1andb2", "b1andb1"),
                        script.replace("off-1]=3", "off-1]=2"), script.replace("id,2", "id,3"),
                        script.replace(extra, "andf()orb3"), script.replace("off==1", "off==2"),
                        script + "Duel.SelectOption(tp,1,2)"):
            self.assertIsNone(optional_lines(altered, strings, 55))
        self.assertIsNone(optional_lines(script, strings[:2]+["结束"], 55))

    def test_same_wire_options_when_the_effect_is_copied(self):
        cards = Cards.load()
        reader = Reader(cards)
        view = Converter(cards, *tables())
        tell = Teller(cards)
        for code, offset in ((4582942, 1), (31971040, 1), (28273805, 0)):
            mid = next(k for k, v in cards.md.items() if v == code)
            for n in (2, 3):
                with self.subTest(code=code, size=n):
                    # The resolving card supplied no option text of its own.
                    actions = [reader.option("RunDialog", 6, dict(api="dialog", args=[i], text_id=words))
                               for i, words in enumerate([mid, mid | 1 << 16, 418][:n])]
                    menu = np.zeros((n, MENU_COLS), dtype=np.uint8)
                    view.actor = 0
                    q = Question.__new__(Question)
                    q.me, q.messages, q.tell = 1, [], tell
                    q.aux = view.menu(dict(resolving=0, chain=[]), dict(actions=actions), menu, [], 14, range(n), 0)
                    accept = q.option()
                    self.assertEqual(q.messages, [bytes((wire.SELECT_OPTION, 1, n)) +
                                                   struct.pack(f"<{n}I", *(code * 16 + i + offset for i in range(n)))])
                    self.assertEqual(accept(struct.pack("<I", n-1)), (n-1, ()))

    def test_a_closing_label_must_belong_to_one_ordered_group(self):
        def choice(code, number):
            return dict(api="dialog", text_id=1, option_code=code, md_effect=number)
        end = dict(api="dialog", text_id=418)
        first, second = [choice(4582942, i) for i in (0, 1)]
        self.assertEqual(Converter.option_source([first, second, end]), 4582942)
        view = Converter(Cards.load(), *tables())
        view.actor = 4582942
        for rows in ([first, choice(31971040, 1), end], [second, first, end], [first, first, end],
                     [first, choice(4582942, 8), end], [first, end]):
            with self.assertRaises(Unclear):
                view.menu(dict(resolving=0, chain=[]), dict(actions=rows),
                          np.zeros((len(rows), MENU_COLS), dtype=np.uint8), [], 14, range(len(rows)), 0)
        self.assertFalse(Converter.option_source([first, dict(end, text_id=452)]))
        self.assertFalse(Converter.option_source([end]))

    def test_native_options_keep_their_absolute_numbers_even_when_hidden(self):
        catalogue = Cards.load()
        view = Converter(catalogue, *tables())
        tell = Teller(catalogue)
        for code, rows, expected in (
            (9491461, [0, 1], [2, 3, 4]),
            (9491461, [1], [3, 4]),
            (48016074, [0, 1, 2, 3], [1, 2, 3, 4, 5]),
            (48016074, [0, 2], [1, 3, 5]),
            (197042, [0], [0, 2]),
            (197042, [1], [1, 2]),
            (11654067, [0, 1], [0, 1, 2]),
            (3635138, [1], [3, 4]),
            (54399598, [0, 1], [1, 2, 3]),
            (897409, [0], [1, 3]),
            (897409, [1], [2, 3]),
            (897409, [0, 1], [1, 2, 3]),
        ):
            with self.subTest(code=code, rows=rows):
                lines = [view.line(code, row) for row in rows] + [view.general(code, 452)]
                self.assertEqual([tell.text(line) for line in lines], [code * 16 + i for i in expected])
                self.assertIsNone(view.line(code, len(expected) + 8))
                self.assertIsNone(view.general(code, 453))
        self.assertIsNone(view.general(0, 452))
