"""A pile position may be reused or move, even when every name is identical."""

import unittest

from duelframe.shadow.course import Course
from duelframe.shadow.ledger import DECK, GRAVE, HAND, OUT, Ledger
from duelframe.shadow.piles import Arrivals


def slot(zone, index=0, up=True, owner=0):
    return owner | (zone << 1) | (index << 6) | (int(up) << 14)


class PileHistory(unittest.TestCase):
    def setUp(self):
        self.book = Ledger(lambda *_: True)
        self.arrivals = Arrivals()

    def send(self, rows, refs=(), backs=()):
        self.arrivals.read(len(self.book.rows), rows, refs, backs)
        self.book.read(rows, arrivals=self.arrivals)

    def test_activating_the_earlier_copy_keeps_its_line_through_a_return(self):
        grave, down = slot(GRAVE), slot(DECK, up=False)
        self.send([["CardMove", 0, down, grave, 101]])
        # A second copy arrives just before the first one is promoted to
        # the same display slot, activated and moved to the banished pile.
        self.send([
            ["CardMove", 0, down, grave + 64, 101],
            ["CardHappen", grave + 64, 101, 0, 101],
            ["CardMove", 0, grave + 64, slot(OUT), 101],
        ], [[2, 1], [3, 1]])
        first, other = self.book.about[:2]
        self.assertNotEqual(first, other)
        self.assertEqual(self.book.at[0, GRAVE], [other])
        self.assertEqual(self.book.at[0, OUT], [first])
        self.send([
            ["CardLockon", 0, OUT, 0, 0],
            ["CardMove", 0, slot(OUT), slot(HAND, up=False), 101],
            ["CardLockon", 0, HAND, 2, 101],
            ["HandShuffle", 0, 0, 0, 0],
        ], [[4, 3], [5, 3]])
        self.assertEqual(self.book.about[2:7], [first]*5)
        self.assertEqual(self.book.of[self.book.at[0, HAND][0]], self.book.of[first])
        self.assertEqual(self.book.entries, {other: 2})
        self.assertEqual(self.book.odd, [])

    def test_anonymous_back_and_two_equal_reveals_keep_distinct_origins(self):
        back = slot(OUT, up=False)
        deck = slot(DECK, up=False)
        self.send([
            ["CardMove", 0, deck, back, 0],
            ["CardMove", 0, deck, back + 64, 0],
            ["CardMove", 0, deck, slot(OUT, 2), 101],
        ])
        first, second, visible = self.book.about
        self.send([["CardLockon", 0, OUT | 512, 0, 0]], backs=[[3, 2]])
        self.assertEqual(self.book.at[0, OUT], [first, visible, second])
        self.assertEqual(self.book.card(3)[0], 0)
        self.send([
            ["CardFlipTurn", slot(OUT, 2), 1, 0, 101],
            ["CardFlipTurn", slot(OUT), 1, 0, 101],
            ["CardMove", 0, slot(OUT, 2), deck, 101],
            ["CardLockon", 0, OUT | 256, 0, 0],
        ], [[6, 2], [7, 1]], [[4, 2], [5, 1]])
        self.assertEqual(self.book.about[3:], [second, second, first, second, visible])
        self.assertEqual(self.book.at[0, OUT], [first, visible])
        self.assertEqual(self.book.entries, {visible: 3, first: 6})
        self.assertEqual(self.arrivals.copy().origin(6), (5, 0, OUT))

    def test_legacy_flip_uses_its_slot_and_does_not_take_a_face_up_copy(self):
        deck = slot(DECK, up=False)
        self.send([
            ["CardMove", 0, deck, slot(OUT, up=False), 0],
            ["CardMove", 0, deck, slot(OUT, 1), 101],
            ["CardFlipTurn", slot(OUT), 1, 0, 101],
            ["CardFlipTurn", slot(OUT, up=False), 0, 0, 0],
            ["CardLockon", 0, OUT | 256, 0, 0],
        ], [[3, 2], [4, 1]])
        a,b = self.book.about[:2]
        self.assertEqual(self.book.about[2:], [a,a,b])
        self.assertEqual(self.book.face[a], 0)
        self.assertEqual(self.book.face[b], 1)
        self.assertEqual(self.book.entries, {a: 4, b: 2})

    def test_a_verified_origin_cannot_fall_back_to_a_namesake(self):
        self.send([["CardMove", 0, slot(DECK, up=False), slot(GRAVE, i), 101] for i in range(2)])
        self.book.entries.pop(self.book.about[0])
        with self.assertRaisesRegex(ValueError, "ledger arrival"):
            self.send([["CardHappen", slot(GRAVE, 1), 101, 0, 101]], [[2, 1]])

    def covered_group(self, count, *, stamps=(), same=(), extra=(), chain_end=True, offset=0):
        # Identical public copies are separated by another card. Each
        # resolution highlight shows only the last slot of the pile.
        names = [101, 202] + [101] * (count-1) + [303]
        self.send([["CardMove", 0, slot(DECK, up=False), slot(GRAVE, i), name]
                   for i, name in enumerate(names)])
        start = len(names)
        marks = [["CardLockon", 0, GRAVE | ((start-1) << 8), 1, 0] for _ in range(count)]
        self.arrivals.read(start, marks, [], grave_marks=stamps)
        self.book.read(marks, aimed={n: (101, 1) for n in range(start, start+count)},
                       same=same, arrivals=self.arrivals)
        # A different chain puts a payment above the whole group.
        if chain_end:
            self.send([["ChainEnd", 0, 0, 1, 404]])
        self.send([["CardMove", 0, slot(6), slot(GRAVE, start+offset), 404], *extra])
        return start

    def test_later_public_departures_identify_the_promoted_group_in_either_order(self):
        for order in ((1, 3), (3, 1), (1, 4, 3), (4, 1, 3), (3, 4, 1)):
            with self.subTest(order=order):
                self.setUp()
                book = self.book
                start = self.covered_group(len(order))
                paths = [book.of[s] for s in book.about[:start]]
                expected = [paths[entry-1] for entry in order]
                for j, entry in enumerate(order):
                    self.send([["CardMove", 3 << 16, slot(GRAVE, 2), slot(j), 101]],
                              [[len(book.rows), entry]])
                    self.assertEqual(book.of[book.about[-1]], expected[j])
                self.assertEqual([book.of[s] for s in book.about[start:start+len(order)]], expected)
                self.assertEqual([book.of[s] for s in book.about[:start]], paths)
                self.assertEqual([book.entries[s] for s in book.at[0, GRAVE]], [2, start, start+len(order)+2])
                self.assertEqual(book.changed, None if order == (3, 1) else start)
                self.assertFalse(book.odd)

    def test_anonymous_group_never_overrules_numbered_marks_or_an_intervening_use(self):
        for issue in ("numbered", "partial", "repeated", "reused", "outside"):
            with self.subTest(issue=issue):
                self.setUp()
                stamps = {"numbered": [[4, 3], [5, 1]], "partial": [[4, 3]]}.get(issue, [])
                extra = [["CardHappen", slot(GRAVE, 4), 404, 0, 404]] if issue == "reused" else []
                self.covered_group(2, stamps=stamps, same={5} if issue == "repeated" else (), extra=extra)
                book = self.book
                before = list(book.of), dict(book.entries)
                index = 0 if issue == "outside" else 2
                with self.assertRaisesRegex(ValueError, "ledger slot"):
                    self.send([["CardMove", 3 << 16, slot(GRAVE, index), slot(2), 101]],
                              [[len(book.rows), 1]])
                self.assertEqual((book.of, book.entries), before)

    def test_group_requires_all_surviving_arrivals_and_the_actual_cover_position(self):
        for issue in ("member", "cover", "offset"):
            with self.subTest(issue=issue):
                self.setUp()
                self.covered_group(3, offset=int(issue == "offset"))
                book = self.book
                if issue != "offset":
                    book.entries[book.at[0, GRAVE][3 if issue == "member" else -1]] = 99
                before = list(book.of), dict(book.entries)
                with self.assertRaisesRegex(ValueError, "ledger slot"):
                    self.send([["CardMove", 3 << 16, slot(GRAVE, 2), slot(2), 101]], [[len(book.rows), 1]])
                self.assertEqual((book.of, book.entries), before)

    def test_repeated_face_up_highlights_never_take_a_matching_banished_back(self):
        self.send([["CardMove", 0, slot(DECK, up=False), slot(OUT, i, i != 0), 101] for i in range(3)])
        book = self.book
        back = book.about[0]
        marks = [["CardLockon", 0, OUT | (2 << 8), 1, 0] for _ in range(3)]
        book.read(marks, aimed={i: (101, 1) for i in range(3, 6)})
        self.assertEqual(book.at[0, OUT][0], back)
        self.assertNotIn(book.of[back], {book.of[s] for s in book.about[3:]})
        self.assertTrue(all(book.face[s] for s in book.about[3:]))

    def test_a_group_cannot_reuse_a_numbered_first_copy_as_a_single_target(self):
        self.covered_group(2, stamps=[[4, 3]], chain_end=False)
        book = self.book
        before = list(book.about), dict(book.entries)
        with self.assertRaisesRegex(ValueError, "ledger slot"):
            self.send([["CardMove", 3 << 16, slot(GRAVE, 3), slot(2), 101]], [[len(book.rows), 3]])
        self.assertEqual((book.about[:-1], book.entries), before)

    def test_public_and_anonymous_sources_reject_bad_indices_before_reordering(self):
        for i in (0, 3):
            for view in ("CardLockon", "CardMove", "CardHappen", "CardFlipTurn"):
                for hidden in (False, True):
                    if hidden and view == "CardHappen":
                        continue
                    with self.subTest(i=i, view=view, hidden=hidden):
                        self.setUp()
                        name = 0 if hidden else 101
                        deck, place = slot(DECK, up=False), slot(OUT, i, not hidden)
                        self.send([["CardMove", 0, deck, slot(OUT, j, not hidden), name] for j in range(2)])
                        row = {
                            "CardLockon": [view, 0, i << 8 | OUT, 0, 0],
                            "CardHappen": [view, place, name, 0, name],
                            "CardMove": [view, 0, place, deck, name],
                            "CardFlipTurn": [view, slot(OUT, i, hidden), int(hidden), 0, 101 if hidden else 0],
                        }[view]
                        before = list(self.book.at[0, OUT])
                        with self.assertRaisesRegex(ValueError, "ledger slot"):
                            self.send([row], **{("backs" if hidden else "refs"): [[2, 2]]})
                        self.assertEqual(before, self.book.at[0, OUT])

    def test_only_verified_cost_arrivals_can_cover_a_highlighted_target(self):
        for issue in ("valid", "wrong mark", "interrupted", "wrong entry"):
            with self.subTest(issue=issue):
                self.setUp()
                self.send([["CardMove", 0, slot(DECK, up=False), slot(GRAVE, i), 101]
                           for i in range(2)])
                first = self.book.about[0]
                self.send([
                    ["CardLockon", 0, GRAVE | 256, 1 if issue != "wrong mark" else 0, 0],
                    ["CardHappen", slot(18, up=False), 102, 0, 0],
                    ["CardMove", 8 << 16, slot(2), slot(GRAVE, 2), 102],
                ])
                if issue == "interrupted":
                    self.send([["ChainEnd", 0, 0, 1, 102]])
                if issue == "wrong entry":
                    self.book.entries[self.book.at[0, GRAVE][-1]] = 17
                move = ["CardMove", 3 << 16, slot(GRAVE, 1), slot(2), 101]
                refs = [[len(self.book.rows), 1]]
                if issue == "valid":
                    self.send([move], refs)
                    self.assertEqual(self.book.of[self.book.at[0, 2][0]], self.book.of[first])
                    self.assertEqual(self.book.about[2], self.book.about[-1])
                    self.assertEqual({self.book.of[s] for s in self.book.meant}, {self.book.of[first]})
                    self.assertEqual(self.book.changed, 2)
                else:
                    with self.assertRaisesRegex(ValueError, "ledger slot"):
                        self.send([move], refs)

    def test_correcting_a_late_target_preserves_the_previous_link(self):
        self.send([["CardMove", 0, slot(DECK, up=False), slot(GRAVE, i), 101]
                   for i in range(2)])
        self.send([["CardHappen", slot(GRAVE, 1), 101, 0, 101]], [[2, 2]])
        self.send([["CardLockon", 0, GRAVE | 256, 1, 0],
                   ["CardMove", 8 << 16, slot(2), slot(GRAVE, 2), 102],
                   ["CardMove", 3 << 16, slot(GRAVE, 1), slot(2), 101]], [[5, 1]])
        a,b = self.book.about[:2]
        self.assertEqual(self.book.of[self.book.about[2]], self.book.of[b])
        self.assertEqual(self.book.of[self.book.about[3]], self.book.of[a])
        self.assertIn(self.book.at[0, GRAVE][0], self.book.meant)
        self.assertIn(self.book.at[0, 2][0], self.book.meant)

    def test_course_passes_the_validated_reference_between_intervals(self):
        s = Course()
        s.him, s.me = 1, 0
        s.uids, s.asked, s.want, s.battle_steps = [], [], [], {}
        s.book, s.arrivals = self.book, self.arrivals
        counts = [[0]*18 for _ in range(2)]
        counts[1][GRAVE] = 2
        board = dict(my_player=0, counts=counts,
                     cards=[dict(player=1, locate=GRAVE, index=i, card_id=101, face_up=True)
                            for i in range(2)])

        def give(log, refs):
            facts = dict(log=log, log_at=len(s.want), pile_refs=refs, hand=[], ask=["WaitInput", 2, 0, 0])
            s.tell(dict(facts=facts, frame=dict(board=board)))

        give([["CardMove", 0, slot(DECK, up=False, owner=1), slot(GRAVE, i, owner=1), 101]
              for i in range(2)], [])
        give([["CardHappen", slot(GRAVE, 1, owner=1), 101, 0, 101]], [[2, 1]])
        self.assertEqual(s.book.about[2], s.book.about[0])
        self.assertEqual(s.book.at[1, GRAVE], list(reversed(s.book.about[:2])))
        self.assertFalse(s.book.shuffles)
