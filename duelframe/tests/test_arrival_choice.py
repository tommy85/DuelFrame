"""Arrival numbers distinguish copies with the same changed name."""
import unittest
from collections import Counter
from types import SimpleNamespace
from unittest.mock import Mock

from duelframe.shadow.base import GRAVE, OUT
from duelframe.shadow.rules import Rules


class ArrivalChoice(unittest.TestCase):
    def setUp(self):
        s = self.s = Rules()
        s.next, s.cursor = 0, 0
        self.pile = [7, 9, 11]
        s.card = {7: 100, 9: 100, 11: 300}.__getitem__
        s.seat = SimpleNamespace(pile_entry={7: 2, 9: 5, 11: 6})
        s.public = SimpleNamespace(chain=[])
        s.up = lambda p, i: 1
        s.stats = Counter()
        s.pile = lambda p, z: self.pile if p == 1 else []

    def observation(self, z, names, marks):
        cards = [dict(player=1, locate=z, index=i, card_id=m, face_up=True) for i, m in enumerate(names)]
        labels = [[1, z, i, 100, 101, entry] for i, entry in marks]
        link = dict(number=1, player=1, zone=16, card=44, state=0, targets=[[1, z, 2]])
        facts = dict(pile_names=labels, chain=[link])
        self.s.asked = [dict(end=2, said=[dict(frame=dict(board=dict(cards=cards)), facts=facts)])]
        return facts

    def test_only_missing_arrival_left_the_grave(self):
        self.s.want = [["CardMove", 0, 16545, 27, 100], ["ChainEnd", 257, 2, 1, 44]]
        for entry, expected in ((2, 9), (5, 7), (0, None), (3, None)):
            with self.subTest(entry=entry):
                self.observation(GRAVE, [100,300], [(0,entry)])
                self.assertEqual(self.s.entry_copy(1, GRAVE, 100, self.pile), expected)
        self.observation(GRAVE, [100,300], [])
        self.assertIsNone(self.s.entry_copy(1, GRAVE, 100, self.pile))

    def test_conflicting_evidence_across_prints(self):
        s = self.s
        s.want = [["CardMove", 0, 16545, 27, 100], ["ChainEnd", 257, 2, 1, 44]]
        rows = self.observation(GRAVE, [100, 300], [(0, 5)])["pile_names"]
        for i, entry in ((1, 5), (0, 6), (1, 2), (1, 0), (1., 6)):
            with self.subTest(i=i, entry=entry):
                rows.append([1, GRAVE, i, 300, 301, entry])
                self.assertIsNone(s.entry_copy(1, GRAVE, 100, self.pile))
                rows.pop()
        rows[0][2] = 0.
        self.assertIsNone(s.entry_copy(1, GRAVE, 100, self.pile))

    def test_only_one_pick_is_bound_to_the_departure(self):
        s = self.s
        s.want = [["CardMove", 0, 16545, 27, 100], ["ChainEnd", 257, 2, 1, 44]]
        self.observation(GRAVE, [100, 300], [(0, 5)])
        xs = [(100, 7, GRAVE), (100, 7, GRAVE), (100, 9, GRAVE)]
        self.assertEqual(s.copies(xs, [2]), [0])
        s.entry_copy = Mock(side_effect=AssertionError("cannot identify a group from one exit"))
        s.departed_copy = s.interrupted_target = s.shifted_grave_copy = lambda *a: None
        s.pending_sources = s.rows = lambda *a: []
        s.misplaced = lambda *a: 0
        self.assertEqual(s.copies(xs, [0, 2]), [0, 2])

    def test_check_chain_source_and_orientation(self):
        s = self.s
        s.want = [["CardLockon", 1, 2 << 8 | OUT, 0, 0], ["ChainSet", 257, 16, 1, 44]]
        for key, value in (("number", 2), ("state", 2), ("player", 0), ("zone", 7), ("card", 55)):
            self.observation(OUT, [100, 300, 100], [(0, 5), (2, 2)])["chain"][0][key] = value
            self.assertIsNone(s.entry_copy(1, OUT, 100, self.pile))
        self.observation(OUT, [100, 300, 100], [(0, 5), (2, 2)])
        s.want[0][-1] = 300
        self.assertIsNone(s.entry_copy(1, OUT, 100, self.pile))
        s.want[0] = ["CardMove", 0, 16547, 27, 100]
        self.observation(OUT, [100, 300], [(0, 5)])
        self.assertEqual(s.entry_copy(1, OUT, 100, self.pile), 7)
        s.up = lambda p, i: 0
        self.assertIsNone(s.entry_copy(1, OUT, 100, self.pile))

    def test_public_last_slot_identifies_the_promoted_target(self):
        s = self.s
        s.want = [["CardLockon", 1, 2 << 8 | OUT, 0, 0], ["ChainSet", 257, 16, 1, 44]]
        self.observation(OUT, [100,300,100], [(0,5),(2,2)])
        self.assertEqual(s.entry_copy(1, OUT, 100, self.pile), 7)
        s.asked[0]["said"][0]["facts"]["chain"][0]["targets"] = []
        self.assertIsNone(s.entry_copy(1, OUT, 100, self.pile))
        self.observation(OUT, [100,300,100], [(0,2),(2,2)])
        self.assertIsNone(s.entry_copy(1, OUT, 100, self.pile))
        self.observation(OUT, [100,100,300], [(0,2),(1,5)])
        self.assertIsNone(s.entry_copy(1, OUT, 100, self.pile))

    def test_seen_exit_survives_other_cards_moving_and_reentry(self):
        s = self.s
        s.seat.pile_serial = 6
        s.want = [["CardMove", 0, 16385, 16419, 400],
                  ["CardMove", 0, 16545, 27, 100], ["CardMove", 0, 27, 16545, 100]]
        facts = self.observation(GRAVE, [100, 300, 100], [(0, 5), (2, 8)])
        s.asked[0]["end"] = len(s.want)
        self.assertEqual(s.entry_copy(1, GRAVE, 100, self.pile), 7)
        facts["pile_names"][0][-1], facts["pile_names"][1][-1] = 8, 5
        self.assertIsNone(s.entry_copy(1, GRAVE, 100, self.pile))
        facts["pile_names"][0][-1], facts["pile_names"][1][-1] = 5, 8
        s.want[-1][3] -= 64
        self.assertIsNone(s.entry_copy(1, GRAVE, 100, self.pile))
        s.want[-1][3] += 64
        facts["pile_names"][1][5] = 9
        self.assertIsNone(s.entry_copy(1, GRAVE, 100, self.pile))
        facts["pile_names"].clear()
        self.assertIsNone(s.entry_copy(1, GRAVE, 100, self.pile))

    def test_outside_source_or_conflicting_resolving_chain(self):
        s = self.s
        s.want = [["CardMove", 0, 16545+64, 27, 100], ["ChainEnd", 257, 2, 1, 44]]
        self.observation(GRAVE, [100, 300], [(0, 5)])
        self.assertIsNone(s.entry_copy(1, GRAVE, 100, self.pile))
        s.want = [["CardLockon", 1, 528, 0, 0], ["ChainSet", 257, 16, 1, 44],
                  ["ChainRun", 257, 16, 1, 44], ["ChainStep", 257, 16, 0, 44],
                  ["CardMove", 0, 16545, 27, 100]]
        s.asked[0]["end"] = len(s.want)
        self.assertEqual(s.entry_copy(1, GRAVE, 100, self.pile), 7)
        s.public.chain = [{"number": 1}]
        self.assertIsNone(s.entry_copy(1, GRAVE, 100, self.pile))
        s.public.chain = []
        s.want[3][3] = 9
        self.assertIsNone(s.entry_copy(1, GRAVE, 100, self.pile))

    def test_group_bound_by_all_survivors_and_visible_arrivals(self):
        s = self.s
        self.pile[:] = [7, 13, 11, 9, 15, 17]
        s.card = {7: 100, 9: 100, 11: 300, 13: 300, 15: 100, 17: 300}.__getitem__
        s.seat.pile_entry.update({13: 8, 15: 9, 17: 10})
        locks = [["CardLockon", 1, 5 << 8 | GRAVE, 0, 0]] * 4
        s.want = locks + [["ChainSet", 257, 16, 1, 44]]
        facts = self.observation(GRAVE, [300, 100, 100, 300, 100, 300], [(1, 9), (2, 2), (4, 5)])
        facts["chain"][0]["targets"] = [[1, GRAVE, 5]]
        s.asked[0]["end"] = len(s.want)
        xs = [(s.card(u), u, GRAVE) for u in (7, 13, 9, 15, 17)]
        self.assertEqual(s.copies(xs, [2, 1, 3, 4]), [0, 1, 2, 4])
        self.assertIsNone(s.entry_targets(xs, locks, [9, 13, 15, 13]))
        facts["chain"][0]["state"] = 1
        self.assertIsNone(s.entry_targets(xs, locks, [9, 13, 15, 17]))
        facts["chain"][0]["state"] = 0
        facts["pile_names"][0][-1] = 2
        self.assertIsNone(s.entry_targets(xs, locks, [9, 13, 15, 17]))

    def test_first_list_uses_its_own_slice_of_the_promoted_group(self):
        s = self.s
        self.pile[:] = [7, 13, 11, 9, 15, 17]
        s.card = {7: 100, 9: 100, 11: 300, 13: 200, 15: 100, 17: 300}.__getitem__
        s.seat.pile_entry.update({13: 8, 15: 9, 17: 10})
        locks = [["CardLockon", 1, 5 << 8 | GRAVE, 0, 0] for _ in range(4)]
        s.want = locks + [["ChainSet", 257, 16, 1, 44]]
        facts = self.observation(GRAVE, [200, 100, 100, 100, 300, 300], [(1, 9), (2, 5), (3, 2)])
        counts = [[0] * 18 for _ in range(2)]
        s.asked[0]["said"][0]["frame"]["board"]["counts"] = counts
        counts[1][GRAVE] = len(self.pile)
        facts["chain"][0]["targets"] = [[1, GRAVE, 5]]
        s.asked[0]["end"] = len(s.want)
        xs = [(100, u, GRAVE) for u in (7, 9, 15)]
        self.assertEqual(s.split_targets(xs, [0, 1], True, [], 1, 2), [1, 0])
        self.assertEqual(s.split_targets(xs, [2, 0], True, [], 2, 3), [1, 0])
        for params in ((True, [], 1, 1), (True, [], 3, 3), (False, [], 1, 2), (True, [15], 1, 2)):
            self.assertIsNone(s.split_targets(xs, [0, 1], *params))
        for index in (-1, 3, True, 1.0):
            self.assertIsNone(s.split_targets(xs, [0, index], True, [], 1, 2))
        counts[1][GRAVE] += 1
        self.assertIsNone(s.split_targets(xs, [0, 1], True, [], 1, 2))
        counts[1][GRAVE] -= 1
        facts["pile_names"].append([0, GRAVE, 0, 300, 301, 2])
        self.assertIsNone(s.split_targets(xs, [0, 1], True, [], 1, 2))
        facts["pile_names"].pop()
        self.assertIsNone(s.entry_targets(xs + [(300, 11, GRAVE)], locks, [7, 9]))
        self.assertIsNone(s.entry_targets(xs[1:], locks, [9, 15]))
        self.assertIsNone(s.entry_targets(xs, locks, [7, 7]))
        locks[-1][4] = 200
        self.assertIsNone(s.entry_targets(xs, locks, [7, 9]))
        locks[-1][4] = 0
        facts["pile_names"][0][-1] = 8
        self.assertIsNone(s.entry_targets(xs, locks, [7, 9]))
        facts["pile_names"][0][-1] = 9
        s.seat.pile_entry[13] = 2
        self.assertIsNone(s.entry_targets(xs, locks, [7, 9]))
        s.seat.pile_entry[13] = 8
        self.pile[:] = [15, 13, 11, 9, 7, 17]
        self.assertIsNone(s.entry_targets(xs, locks, [7, 9]))

    def test_departure_in_a_multi_card_cost_cannot_steal_another_pick(self):
        s = self.s
        s.want = [["CardMove", 1 << 24, 16545, 16419, 300],
                  ["CardMove", 1 << 24, 16481, 16483, 100]]
        self.observation(GRAVE, [100], [(0, 5)])
        self.assertEqual(s.copies([(100, 7, GRAVE), (100, 9, GRAVE), (300, 11, GRAVE)],
                                  [2, 1]), [2, 0])

    def test_promoted_grave_activation_uses_same_chain_source(self):
        s = self.s
        s.want = [["CardHappen", 16545, 101, 12 << 16, 100],
                  ["CardLockon", 1, 17, 0, 0], ["ChainSet", 257, 16, 1, 100]]
        facts = self.observation(GRAVE, [100, 300, 100], [(0, 5), (2, 2)])
        facts["chain"][0].update(card=100, effect=12, now=[1, GRAVE, 2], targets=[[1, OUT, 0]])
        s.asked[0]["end"] = len(s.want)
        self.assertEqual(s.activated_copy(1, GRAVE, 100, 0, 9), 7)
        facts["chain"][0]["now"] = [1, GRAVE, 1]
        self.assertEqual(s.activated_copy(1, GRAVE, 100, 0, 9), 9)

    def test_unmarked_duplicates_still_constrain_the_survivor_order(self):
        s = self.s
        self.pile.append(13)
        s.card = {7: 100, 9: 100, 11: 300, 13: 300}.__getitem__
        s.seat.pile_entry[13] = 8
        s.want = [["CardMove", 1 << 24, 16609, 16419, 300],
                  ["CardMove", 1 << 24, 16545, 16483, 100]]
        self.observation(GRAVE, [100, 300], [(0, 5)])
        self.assertEqual(s.entry_copy(1, GRAVE, 100, self.pile), 7)
        self.observation(GRAVE, [300, 100], [(1, 5)])
        self.assertIsNone(s.entry_copy(1, GRAVE, 100, self.pile))

    def test_successive_lists_have_one_publicly_proven_target_each(self):
        s = self.s
        lock = ["CardLockon", 1, 528, 0, 0]
        s.want = [lock, lock, ["ChainSet", 257, 16, 1, 44]]
        facts = self.observation(GRAVE, [100, 300, 100], [(0, 5), (2, 2)])
        s.asked[0]["end"] = 3
        s.uids = []
        # The first and second menus can include other piles as well.
        rows = [(100, 9, GRAVE), (100, 7, GRAVE), (300, 11, GRAVE), (300, 17, OUT)]
        self.assertEqual(s.successive_target(rows), 2)
        self.assertIsNone(s.successive_target(rows, [11]))
        s.asked[0]["end"] = 4
        self.assertIsNone(s.successive_target(rows))
        s.asked[0]["end"] = 3
        s.cursor = 1
        self.assertIsNone(s.successive_target(rows))
        s.uids, s.cursor = [11], 1
        self.assertEqual(s.successive_target(rows[:2]), 1)
        self.assertIsNone(s.successive_target([rows[0], rows[-1]]))
        self.assertIsNone(s.successive_target([rows[1], rows[1]]))
        s.uids = [9]
        self.assertIsNone(s.successive_target(rows))
        s.uids = [11]
        facts["chain"][0]["card"] = 45
        self.assertIsNone(s.successive_target(rows))
        facts["chain"][0]["card"] = 44
        s.asked[0]["end"] = 2
        self.assertIsNone(s.successive_target(rows))
        s.asked[0]["end"] = 3
        facts["pile_names"].clear()
        self.assertIsNone(s.successive_target(rows))

    def test_all_three_public_promotions_in_order(self):
        s = self.s
        self.pile[:] = [7, 11, 9, 13]
        s.card = {7: 100, 9: 100, 11: 300, 13: 400}.__getitem__
        s.seat.pile_entry[13] = 8
        s.want = [["CardLockon", 1, 784, 0, 0]] * 3 + [["ChainSet", 257, 16, 1, 44]]
        facts = self.observation(GRAVE, [400, 300, 100, 100], [(2, 2), (3, 5)])
        s.asked[0]["end"] = 4
        facts["chain"][0]["targets"] = [[1, GRAVE, 3]]
        s.uids = []
        for i, chosen in enumerate((11, 7, 9)):
            s.cursor = i
            menu = [(s.card(u), u, GRAVE) for u in self.pile[::-1] if u not in s.uids]
            self.assertEqual(menu[s.successive_target(menu)][1], chosen)
            self.pile.remove(chosen)
            self.pile.append(chosen)
            s.uids.append(chosen)
