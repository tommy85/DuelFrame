"""A public field name is a query attribute, separate from the printed code."""
import importlib.util
import struct
from types import SimpleNamespace
import unittest

from duelframe.live.roomstate import FACE, Room
from duelframe.live.table import Seat
from duelframe.room import wire
from duelframe.room.field import Card, Field
from duelframe.room.tell import Teller
from duelframe.shadow.engine import Public
from duelframe.shadow.shadow import Shadow


class CurrentName(unittest.TestCase):
    def setUp(self):
        self.room = Room(0)
        self.room.s.order = [dict(pos=3 << 8, uid=40)]
        self.entity = dict(uid=40, id=100, flags=FACE)
        self.entity[("card",)] = 101
        self.room.s.cards = [self.entity]
        self.room.s.place[0, 3]["count"] = 1
        self.seat = Seat(self.room, Public(self.room), 0, "test")
        self.tell = Teller(SimpleNamespace(md={100: 200, 101: 201, 102: 202}, art={202: 201},
                                           stats={200: (33, 1, 2, 3, 400, 500)}))
        self.tell.field = Field(0)
        self.card = Card(200, 1)
        self.tell.field.zones[0, wire.MZONE, 3] = self.card
        self.tell.slots = {}
        self.tell.board = dict(counts=[[0] * 18 for _ in range(2)])
        self.tell.out = []

    def read(self):
        board = self.seat.board()
        facts = self.seat.facts(board, [])
        return board["cards"][0], facts["field"][0]

    def emit(self, visible, state):
        self.tell.stands(0, 3, visible, state)
        self.tell.zone(0, 3)
        return self.tell.out[-1]

    def test_room_current_name_and_printed_identity_survive_a_round_trip(self):
        for current, expected in ((101, 201), (102, 201), (100, 200), (0, 200)):
            self.entity[("card",)] = current
            visible, state = self.read()
            self.assertEqual(visible["card_id"], 100)
            self.assertEqual(state.get("current_id", 0), current)
            packet = self.emit(visible, state)
            # The first three slots are empty segments, followed by size and flags.
            self.assertEqual(struct.unpack_from("<I4xI", packet, 3 + 3 * 4 + 8), (200, expected))
            self.assertEqual(self.card.code, 200)

    def test_field_names_are_not_cached_in_piles_or_on_a_hidden_monster(self):
        visible, state = self.read()
        self.emit(visible, state)
        for zone in (wire.HAND, wire.GRAVE, wire.REMOVED):
            raw = self.tell.query(self.card, (0, zone, 0, 1), wire.SCALES)
            self.assertEqual(struct.unpack_from("<I4xI", raw, 8), (200, 200))
        self.entity["flags"] = 0
        visible, state = self.read()
        self.assertNotIn("current_id", state)
        stale = dict(state, current_id=101)
        self.emit(visible, stale)
        raw = self.tell.query(self.card, (0, wire.MZONE, 3, 8), wire.LINKS)
        self.assertEqual(struct.unpack_from("<I4xI", raw, 8), (200, 200))
        self.tell.me = 1
        self.assertEqual(self.tell.query(self.card, (0, wire.MZONE, 3, 8), wire.LINKS), wire.hidden(wire.LINKS))

    def test_shadow_compares_new_names_and_replays_older_journals(self):
        shadow = Shadow.__new__(Shadow)
        shadow.room = True
        def frame(**data):
            return dict(frame=dict(window="WaitInput"), facts=dict(
                ask=["WaitInput", 2, 0, 2], field=[dict(at=[0, 3], **data)], players=[]))
        changed, original, old = frame(current_id=101), frame(current_id=100), frame()
        self.assertEqual(shadow.comparable(changed, old), shadow.plain(old))
        self.assertNotEqual(shadow.comparable(changed, original), shadow.plain(original))
        self.assertNotEqual(shadow.comparable(old, changed), shadow.plain(changed))
        self.assertEqual(changed["facts"]["field"][0]["current_id"], 101)

    @unittest.skipUnless(importlib.util.find_spec("ladder_sdk"), "requires Agent Ladder SDK 1.9")
    def test_sdk_and_training_export_preserve_both_codes(self):
        from ladder_sdk._client.netduel.board import ShadowBoard
        from ladder_sdk.observation import public_message
        from duelframe.room.samples import public_packets
        packet = self.emit(*self.read())
        code, body = public_message(packet[0], packet[1:])
        self.assertEqual(list(public_packets([packet])), [(bytes([code]) + body).hex()])
        for player in (0, 1):
            board = ShadowBoard()
            board.start(player, [], [])
            board.apply(code, body)
            card = board.zone(0, wire.MZONE)[3]
            self.assertEqual((card.code, card.alias), (200, 201))
