"""A transfer carries a public refresh at the address of the move."""
import importlib.util
import struct
from types import SimpleNamespace
import unittest

from duelframe.live.roomstate import FACE, Room
from duelframe.live.table import Seat
from duelframe.room import wire
from duelframe.room.field import Card, Field
from duelframe.room.tell import Teller
from duelframe.shadow.engine import BANISHED, DECK, EXTRA, GRAVE, HAND, Public


def slot(owner, zone, index=0, up=True):
    return owner | zone << 1 | index << 6 | int(up) << 14


class PileRefresh(unittest.TestCase):
    def setUp(self):
        self.t = Teller(SimpleNamespace(md={100: 200, 101: 201, 102: 202}, art={202: 201},
                                       stats={200: (33, 1, 2, 3, 400, 500)}))
        self.t.field = Field(0)
        self.t.turn, self.t.phase, self.t.lp = 0, 4, [8000, 8000]
        self.card = Card(200, 1)
        self.card.now = 2500, 2500
        self.card.state = dict(level=5), dict(current_id=101)
        self.t.field.zones[0, wire.MZONE, 3] = self.card
        self.t.out = []
        self.t.zone(0, 3)
        self.initial = self.t.out[0]

    def transfer(self, *, observer=1, zone=GRAVE, up=True, alias=100, legacy=False):
        counts = [[0] * 18 for _ in range(2)]
        counts[0][zone] = 1
        visible = observer == 0 or up
        printed = 100 if visible else 0
        card = dict(player=0, locate=zone, index=0, face_up=up, card_id=printed)
        board = dict(my_player=observer, turn_player=0, phase=2, lp=[8000, 8000], counts=counts, cards=[card])
        facts = dict(hand=[], extra=[], field=[], resolving=0)
        if not legacy:
            facts.update(pile_names=[[0, zone, 0, printed, alias]] if up and alias else [])
        row = ["CardMove", 0, slot(0, 3), slot(0, zone, up=up), printed]
        return self.t.hear([(row, None)], 0, facts, board)

    @unittest.skipUnless(importlib.util.find_spec("ladder_sdk"), "requires Agent Ladder SDK 1.9")
    def test_move_resets_field_stats_and_name_before_the_next_decision(self):
        from ladder_sdk._client.netduel.board import ShadowBoard, parse_query_segments
        from ladder_sdk.observation import public_message
        out = self.transfer()
        self.assertEqual([m[0] for m in out[:2]], [wire.MOVE, wire.UPDATE_CARD])
        self.assertEqual(out[1][:4], bytes([7, 0, wire.GRAVE, 0]))
        self.assertEqual(struct.unpack_from("<2I", out[1], 4), (80, 0xf81fff))
        for player in range(2):
            b = ShadowBoard()
            b.start(player, [], [])
            b.apply(*public_message(self.initial[0], self.initial[1:]))
            self.assertEqual(b.zone(0, wire.MZONE)[3].alias, 201)
            for raw in out:
                msg, body = public_message(raw[0], raw[1:])
                if msg == wire.UPDATE_CARD:
                    self.assertNotIn("reason", parse_query_segments(body[3:])[0])
                b.apply(msg, body)
            c = b.zone(0, wire.GRAVE)[0]
            self.assertEqual((c.code, c.alias, c.level, c.attack, c.defense), (200, 200, 3, 400, 500))

    def test_a_graveyard_name_change_can_survive_leaving_the_field(self):
        out = self.transfer(alias=102)
        self.assertEqual(struct.unpack_from("<I4xI", out[1], 12), (200, 201))

    def test_no_move_name_changes_and_pile_refresh(self):
        self.transfer(alias=102)
        self.t.out = []
        self.t.zone(0, GRAVE)
        self.assertEqual(struct.unpack_from("<I4xI", self.t.out[0], 11), (200, 201))
        def current(name):
            facts = dict(self.t.facts, pile_names=[[0, GRAVE, 0, 100, name]])
            packets = self.t.hear([], 1, facts, self.t.board)
            return [struct.unpack_from("<I4xI", msg, 12) for msg in packets if msg[0] == wire.UPDATE_CARD]
        self.assertEqual(current(101), [])
        self.assertEqual(current(100), [(200, 200)])
        self.assertEqual(current(101), [(200, 201)])
        self.assertEqual(current(101), [])
        out = self.t.hear([], 1, dict(self.t.facts, pile_names=[]), self.t.board)
        self.assertEqual([struct.unpack_from("<I4xI", msg, 12) for msg in out if msg[0] == wire.UPDATE_CARD],
                         [(200, 200)])

    def two_copies(self, arrivals):
        self.transfer()
        first, more = self.card, Card(200, 1)
        self.t.field.zones[0, wire.MZONE, 2] = more
        board = self.t.board
        board["counts"][0][GRAVE] = 2
        board["cards"].append(dict(board["cards"][0], index=1))
        facts = dict(self.t.facts, pile_names=[[0, GRAVE, k, 100, 100+k, *entry]
                                               for k, entry in enumerate(arrivals)])
        out = self.t.hear([(["CardMove", 0, slot(0, 2), slot(0, GRAVE, 1), 100], None)], 1, facts, board)
        self.assertEqual([x for x in self.t.field.pile(0, GRAVE)], [first, more])
        return [m for m in out if m[0] == wire.UPDATE_CARD]

    def test_promoted_copy_keeps_its_name_and_address(self):
        newer, older = self.two_copies([[2], [1]])
        self.assertEqual((newer[3], struct.unpack_from("<I", newer, 20)[0]), (1, 200))
        self.assertEqual((older[3], struct.unpack_from("<I", older, 20)[0]), (0, 201))
        self.assertEqual([self.t.slots[0, GRAVE, i][2] for i in range(2)], [1, 0])
        self.assertIs(self.t.field.find(0, GRAVE, 1, 200), self.card)
        facts = dict(self.t.facts, pile_names=[[0, GRAVE, k, 100, 100] for k in range(2)])
        self.t.hear([], 2, facts, self.t.board)
        self.assertEqual([self.t.slots[0, GRAVE, i][2] for i in range(2)], [1, 0])
        self.assertIs(self.t.field.find(0, GRAVE, 1, 200), self.card)

    def test_different_artworks_of_one_card_use_the_changed_name_entry(self):
        self.two_copies([[], [1]])
        for i, card in enumerate(self.t.board["cards"]):
            card["card_id"] = 101 + i
        for card in self.t.field.pile(0, GRAVE):
            card.code = 201
        self.t.field.promoted.clear()
        self.t.facts["pile_names"] = [[0, GRAVE, 0, 101, 101], [0, GRAVE, 1, 102, 100, 1]]
        self.t.hear([], 2, self.t.facts, self.t.board)
        self.assertEqual(self.card.pile_name, 200)
        self.assertIs(self.t.field.find(0, GRAVE, 1, 201), self.card)

    def test_different_names_require_unambiguous_public_entries(self):
        for entries in ([[], []], [[2], [2]], [[3], [1]]):
            with self.subTest(entries=entries), self.assertRaises(ValueError):
                self.setUp()
                self.two_copies(entries)

    def depart_in_one_interval(self, survivor, *, lock=True, more_targets=(), chain=()):
        self.transfer()
        newer = Card(200, 1)
        self.t.field.zones[0, wire.MZONE, 2] = newer
        board = self.t.board
        board["cards"].append(dict(board["cards"][0], locate=BANISHED))
        board["counts"][0][BANISHED] = 1
        facts = dict(self.t.facts, pile_names=[[0, GRAVE, 0, 100, 101, survivor]])
        events = [["CardMove", 0, slot(0, 2), slot(0, GRAVE, 1), 100]]
        events.extend(["CardLockon", 0, GRAVE | i << 8, 0, 0] for i in more_targets)
        if lock:
            events.append(["CardLockon", 0, GRAVE | 1 << 8, 0, 0])
        events.extend(chain)
        events.append(["CardMove", 0, slot(0, GRAVE, 1), slot(0, BANISHED), 100])
        out = self.t.hear([(row, None) for row in events], 1, facts, board)
        return newer, out

    def test_public_survivor_binds_target_and_move_before_the_next_question(self):
        for survivor in (1, 2):
            for lock in (True, False):
                with self.subTest(survivor=survivor, lock=lock):
                    self.setUp()
                    newer, out = self.depart_in_one_interval(survivor, lock=lock)
                    stay, leave = (self.card, newer) if survivor == 1 else (newer, self.card)
                    self.assertEqual(self.t.field.pile(0, GRAVE), [stay])
                    self.assertEqual((stay.arrival, stay.pile_name), (survivor, 201))
                    self.assertEqual(self.t.field.pile(0, BANISHED), [leave])
                    self.assertEqual(self.t.amended, [])
                    target = bytes((0, wire.GRAVE, 2 - survivor, wire.OPEN))
                    self.assertEqual([m[2:6] for m in out if m[0] == wire.BECOME_TARGET], [target] if lock else [])
                    self.assertEqual([m[5:9] for m in out if m[0] == wire.MOVE][-1], target)

    def test_unknown_public_entry_does_not_excuse_a_wrong_departure(self):
        with self.assertRaisesRegex(ValueError, "unmatched public pile entry"):
            self.depart_in_one_interval(99)

    def test_two_targets_keep_two_distinct_original_positions(self):
        for slot_number in (0, 1):
            with self.subTest(first=slot_number):
                self.setUp()
                _, out = self.depart_in_one_interval(2, more_targets=[slot_number])
                targets = [m for m in out if m[0] == wire.BECOME_TARGET]
                self.assertEqual(targets, [bytes.fromhex("530100100105"), bytes.fromhex("530100100005")])

    def test_three_locks_for_two_copies_have_no_valid_binding(self):
        with self.assertRaisesRegex(ValueError, "ambiguous repeated public target"):
            self.depart_in_one_interval(2, more_targets=[1, 1])

    def test_a_fresh_arrival_and_a_refreshed_printing_are_one_name(self):
        for alias in (100, 101):
            with self.subTest(alias=alias):
                self.setUp()
                self.transfer(alias=alias)
                self.card.status = 8
                self.t.field.zones[0, wire.MZONE, 2] = Card(200, wire.OPEN)
                board = self.t.board
                board["cards"] = []
                board["counts"][0][GRAVE] = 0
                board["counts"][0][DECK] = 2
                lock = ["CardLockon", 0, GRAVE | 1 << 8, 0, 0]
                rows = [["CardMove", 0, slot(0, 2), slot(0, GRAVE, 1), 100], lock, lock,
                        ["CardMove", 0, slot(0, GRAVE, 1), slot(0, DECK, up=False), 100],
                        ["CardMove", 0, slot(0, GRAVE), slot(0, DECK, up=False), 100]]
                if alias != 100:
                    with self.assertRaisesRegex(ValueError, "ambiguous repeated"):
                        self.t.hear([(r, None) for r in rows], 1, dict(self.t.facts, pile_names=[]), board)
                    continue
                out = self.t.hear([(r, None) for r in rows], 1, dict(self.t.facts, pile_names=[]), board)
                self.assertEqual([m[4] for m in out if m[0] == wire.BECOME_TARGET], [0, 1])

    def test_promoted_suffix_addresses_are_not_sdk_addresses(self):
        for same in (False, True):
            with self.subTest(same_printing=same):
                self.setUp()
                self.transfer()
                self.t.cards.art.clear()
                original = self.t.field.pile(0, GRAVE)
                original.extend([Card(201, wire.OPEN, arrival=2), Card(200 if same else 202, wire.OPEN, arrival=3)])
                a, b, c = original
                self.t.pile_serial = 3
                board = self.t.board
                template = board["cards"][0]
                board["cards"] = [dict(template, card_id=mid, index=i) for i, mid in
                                  enumerate([101, 100] if same else [101, 100, 102])]
                board["counts"][0][GRAVE] = len(board["cards"])
                target = ["CardLockon", 0, GRAVE | 2 << 8, 0, 0]
                rows = [target, target, ["ChainSet", 257, 5, 1, 125]]
                if same:
                    rows += [["ChainRun", 257, 5, 1, 125],
                             ["CardMove", 0, slot(0, GRAVE, 2), slot(0, BANISHED), 100]]
                    board["cards"].append(dict(template, locate=BANISHED))
                    board["counts"][0][BANISHED] = 1
                facts = dict(self.t.facts, pile_names=[[0, GRAVE, 1, 100, 102, 3]] if same else [])
                out = self.t.hear([(r, None) for r in rows], 1, facts, board)
                indices = [m[4] for m in out if m[0] == wire.BECOME_TARGET]
                self.assertEqual(indices, [2, 0] if same else [0, 2])
                if same:
                    self.assertEqual(self.t.field.pile(0, BANISHED), [a])
                    self.assertEqual((c.arrival, c.pile_name), (3, 202))
                self.assertIn(b, self.t.field.pile(0, GRAVE))

    def test_another_link_cannot_change_a_previous_target(self):
        set_link = ["ChainSet", 257, 5, 1, 125]
        resolve = ["ChainRun", 257, 5, 1, 125]
        for events, original in (([set_link, resolve], 0),
                                 ([set_link, ["ChainSet", 256, 7, 2, 124], ["ChainRun", 256, 7, 2, 124]], 1)):
            with self.subTest(original=original):
                self.setUp()
                _, out = self.depart_in_one_interval(2, chain=events)
                target, = [m for m in out if m[0] == wire.BECOME_TARGET]
                self.assertEqual(target[4], original)
                self.assertEqual([m[7] for m in out if m[0] == wire.MOVE][-1], 0)

    def test_a_later_link_can_name_the_same_top_card(self):
        self.transfer()
        self.t.cards.art.clear()
        self.t.field.pile(0, GRAVE).extend([Card(201, wire.OPEN, arrival=2), Card(202, wire.OPEN, arrival=3)])
        self.t.pile_serial = 3
        template = self.t.board["cards"][0]
        self.t.board["cards"] = [dict(template, index=i, card_id=mid) for i, mid in enumerate([101, 100, 102])]
        self.t.board["counts"][0][GRAVE] = 3
        lock = ["CardLockon", 0, GRAVE | 2 << 8, 0, 0]
        rows = [lock, lock, ["ChainSet", 257, 5, 1, 125], lock, ["ChainSet", 256, 5, 2, 126]]
        facts = dict(self.t.facts, pile_names=[], chain=[dict(number=i, targets=[[0, GRAVE, 2]]) for i in (1, 2)])
        out = self.t.hear([(r, None) for r in rows], 1, facts, self.t.board)
        indices = [m[4] for m in out if m[0] == wire.BECOME_TARGET]
        self.assertEqual(indices, [0, 2, 2])

    def test_partial_repeat_uses_legacy_order_and_grave_is_always_public(self):
        for mixed in (False, True):
            with self.subTest(both_graves=mixed):
                self.setUp()
                self.partial_repeat(mixed)

    def test_same_set_after_exit_and_return_has_a_new_order(self):
        self.transfer(legacy=True)
        self.t.cards.art.clear()
        pile = self.t.field.pile(0, GRAVE)
        other = Card(200, wire.OPEN, arrival=3)
        pile.extend([Card(201, wire.OPEN, arrival=2), other, Card(202, wire.OPEN, arrival=4)])
        self.card.status = 8
        self.t.pile_serial = 4
        board, template = self.t.board, self.t.board["cards"][0]
        board["counts"][0][GRAVE] = 4
        board["cards"] = [dict(template, index=i, card_id=mid) for i, mid in enumerate([100, 101, 100, 102])]
        self.t.hear([], 1, self.t.facts, board)
        board["cards"] = board["cards"][:2]
        board["counts"][0][GRAVE] = 2
        lock = ["CardLockon", 0, GRAVE | 3 << 8, 0, 0]
        rows = [["CardMove", 0, slot(0, GRAVE), slot(0, BANISHED), 100],
                ["CardMove", 0, slot(0, GRAVE), slot(0, BANISHED, 1), 101],
                ["CardMove", 0, slot(0, BANISHED, 1), slot(0, GRAVE, 2), 101],
                ["CardMove", 0, slot(0, BANISHED), slot(0, GRAVE, 3), 100],
                lock, lock,
                ["CardMove", 0, slot(0, GRAVE, 3), slot(0, DECK, up=False), 102],
                ["CardMove", 0, slot(0, GRAVE, 2), slot(0, DECK, up=False), 100]]
        out = self.t.hear([(r, None) for r in rows], 1, self.t.facts, board)
        self.assertEqual([m[4] for m in out if m[0] == wire.BECOME_TARGET], [3, 1])
        self.assertIs(pile[0], other)
        self.assertEqual(other.arrival, 3)

    def partial_repeat(self, mixed):
        self.transfer(legacy=True)
        self.t.cards.art.clear()
        original = self.t.field.pile(0, GRAVE)
        original[0].status = 8
        original.extend([Card(201, wire.OPEN), Card(200, wire.OPEN), Card(202, wire.OPEN)])
        self.t.pile_serial = 4
        original[2].arrival = 3
        board, template = self.t.board, self.t.board["cards"][0]
        board["cards"] = [dict(template, index=i, card_id=mid) for i, mid in enumerate([100, 102, 101, 100])]
        board["counts"][0][GRAVE] = 4
        self.t.hear([], 1, self.t.facts, board)
        board["cards"] = [dict(template, index=i, card_id=mid) for i, mid in enumerate([101, 100])]
        board["counts"][0][GRAVE] = 2
        if mixed:
            self.t.field.pile(1, GRAVE).append(Card(201, wire.OPEN))
            board["counts"][1][GRAVE] = 1
            board["cards"].append(dict(template, player=1, index=0, card_id=101))
        lock = ["CardLockon", 0, GRAVE | 3 << 8, 0, 0]
        rows = [lock, lock, ["CardMove", 0, slot(0, GRAVE, 3, up=False), slot(0, DECK, up=False), 102],
                ["CardMove", 0, slot(0, GRAVE, 2, up=False), slot(0, DECK, up=False), 100]]
        if mixed:
            rows.insert(2, ["CardLockon", 1, GRAVE, 0, 0])
        out = self.t.hear([(r, None) for r in rows], 1, self.t.facts, board)
        targets = [m for m in out if m[0] == wire.BECOME_TARGET]
        self.assertEqual([m[4] for m in targets], [0, 3, 0] if mixed else [0, 3])
        self.assertEqual((original[1].status, original[1].arrival), (0, 3))
        if mixed:
            self.assertEqual(targets[2][2:], bytes((1, wire.GRAVE, 0, wire.OPEN)))

    def test_a_concealed_banished_card_moves_past_the_public_survivor(self):
        for me in (0, 1):
            with self.subTest(me=me):
                self.setUp()
                self.transfer(observer=me, zone=BANISHED, alias=101)
                hidden = Card(0 if me else 200, wire.CLOSED)
                self.t.field.pile(0, BANISHED).insert(0, hidden)
                board = self.t.board
                board["cards"].append(dict(board["cards"][0], locate=GRAVE))
                board["counts"][0][GRAVE] = 1
                facts = dict(self.t.facts, pile_names=[[0, BANISHED, 0, 100, 101, 1]])
                row = ["CardMove", 0, slot(0, BANISHED, 1, up=False), slot(0, GRAVE), 100]
                out = self.t.hear([(row, None)], 1, facts, board)
                self.assertEqual(self.t.amended, [])
                self.assertEqual(self.t.field.pile(0, GRAVE), [hidden])
                self.assertEqual(self.t.field.pile(0, BANISHED), [self.card])
                self.assertEqual((self.card.pile_name, self.card.arrival), (201, 1))
                move, = [m for m in out if m[0] == wire.MOVE]
                self.assertEqual(move[5:9], bytes((0, wire.REMOVED, 0, wire.CLOSED)))

    def test_promotion_past_a_concealed_copy_does_not_turn_either_over(self):
        for me in (0, 1):
            with self.subTest(me=me):
                self.setUp()
                self.transfer(observer=me, zone=BANISHED, alias=101)
                hidden = Card(200, wire.CLOSED)
                self.t.field.pile(0, BANISHED).append(hidden)
                board = self.t.board
                board["counts"][0][BANISHED] = 2
                board["cards"] = [dict(board["cards"][0], face_up=False, card_id=100 if me == 0 else 0),
                                  dict(board["cards"][0], index=1)]
                facts = dict(self.t.facts, pile_names=[[0, BANISHED, 1, 100, 101, 1]])
                out = self.t.hear([], 1, facts, board)
                self.assertFalse(any(m[0] == wire.UPDATE_DATA and m[2] == wire.REMOVED for m in out))
                self.assertEqual((self.card.position, hidden.position), (wire.OPEN, wire.CLOSED))
                self.assertIs(self.t.field.find(0, BANISHED, 1, 200), self.card)
                self.assertIs(self.t.field.find(0, BANISHED, 0, 200 if me == 0 else 0), hidden)

    def test_two_moves_retain_both_addresses_and_use_the_last_name_only_at_the_end(self):
        self.transfer()
        end = self.t.board
        end["cards"][0]["locate"] = BANISHED
        end["counts"][0][GRAVE], end["counts"][0][BANISHED] = 0, 1
        facts = dict(self.t.facts, pile_names=[[0, BANISHED, 0, 100, 101]])
        rows = [(["CardMove", 0, slot(0, z), slot(0, dest), 100], None)
                for z, dest in [(GRAVE, BANISHED), (BANISHED, GRAVE), (GRAVE, BANISHED)]]
        out = self.t.hear(rows, 1, facts, end)
        self.assertEqual([(m[2], struct.unpack_from("<I", m, 20)[0]) for m in out if m[0] == wire.UPDATE_CARD],
                         [(wire.REMOVED, 200), (wire.GRAVE, 200), (wire.REMOVED, 201)])

    def test_a_later_removal_does_not_renumber_the_earlier_update(self):
        self.transfer()
        self.t.field.zones[0, wire.MZONE, 2] = Card(200, 1)
        facts = dict(self.t.facts, pile_names=[[0, GRAVE, 0, 100, 101]])
        rows = [(["CardMove", 0, slot(0, 2), slot(0, GRAVE, 1), 100], None),
                (["CardMove", 0, slot(0, GRAVE), slot(0, DECK, up=False), 100], None)]
        out = self.t.hear(rows, 1, facts, self.t.board)
        self.assertEqual([m[0] for m in out[:3]], [wire.MOVE, wire.UPDATE_CARD, wire.MOVE])
        self.assertEqual(out[1][3], 1)
        self.assertEqual(self.t.slots[0, GRAVE, 0][2], 0)

    def test_a_concealed_refresh_only_names_the_destination(self):
        out = self.transfer(zone=BANISHED, up=False)
        self.assertEqual(out[1], bytes([7, 0, wire.REMOVED, 0]) + struct.pack("<3I4B", 16, 3, 0, 0, wire.REMOVED, 0, 10))
        self.assertFalse(any(out[0][1:5]))

    def test_no_single_refresh_is_invented_for_an_old_transcript(self):
        self.assertNotIn(wire.UPDATE_CARD, [m[0] for m in self.transfer(legacy=True)])

    def test_mismatched_or_concealed_pile_name_is_rejected(self):
        self.t.board = dict(cards=[dict(player=1, locate=BANISHED, index=0, card_id=0, face_up=False)])
        self.t.facts = dict(pile_names=[[1, BANISHED, 0, 100, 101]])
        self.t.moved = []
        with self.assertRaises(ValueError):
            self.t.refresh_moved()

    def test_only_the_public_name_is_queried(self):
        room = Room(0)
        room.s.order = [dict(pos=1 | GRAVE << 8, uid=11)]
        room.s.cards = [dict(uid=11, id=100, flags=FACE)]
        room.s.cards[0][("card",)] = 101
        s = Seat(room, Public(room), 0, "sample")
        board = s.board()
        board["cards"] = [dict(player=1, locate=z, index=0, face_up=up, card_id=100)
                          for z, up in [(GRAVE, True), (BANISHED, False), (DECK, True), (HAND, True), (EXTRA, False)]]
        calls = []
        read = room.basic
        def basic(*where):
            calls.append(where)
            return read(*where)
        room.basic = basic
        self.assertEqual(s.facts(board, [])["pile_names"], [[1, GRAVE, 0, 100, 101]])
        self.assertEqual(calls, [(1, GRAVE, 0)])
