"""Restore the original script strings for conditional option menus."""
import unittest

from duelframe import Cards
from duelframe.md.view import Converter, tables
from duelframe.room.tell import Teller


class ConditionalOptions(unittest.TestCase):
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
        ):
            with self.subTest(code=code, rows=rows):
                lines = [view.line(code, row) for row in rows] + [view.general(code, 452)]
                self.assertEqual([tell.text(line) for line in lines], [code * 16 + i for i in expected])
                self.assertIsNone(view.line(code, len(expected) + 8))
                self.assertIsNone(view.general(code, 453))
        self.assertIsNone(view.general(0, 452))
