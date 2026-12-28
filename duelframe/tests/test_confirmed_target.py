"""Private selector alignment must be justified by the current public link."""
from types import SimpleNamespace
import struct
import unittest
from unittest.mock import Mock

from duelframe.shadow import engine as d, pending
from duelframe.shadow.base import GRAVE, SLOTS
from duelframe.shadow.shadow import Shadow


class Confirmed(unittest.TestCase):
    def setup(self, player=0):
        s = self.s = Shadow.__new__(Shadow)
        s.him, s.me, s.next, s.cursor = player, 1-player, 0, 2
        s.waiting = ("RunList", player, 6, 0, player)
        s.want = [["LifeDamage", player, -400, 513, 0], ["LifeDamage", player, -400, 512, 0],
                  ["CardLockon", player, (2 << 8) | GRAVE, 0, 0], ["ChainSet", player, 6, 1, 75]]
        s.public = SimpleNamespace(resolving=None, chain=[], locked=[],
            activating=dict(player=player, zone=6, card=75, uid=22, effect=11))
        self.link = dict(number=1, state=0, player=player, zone=6, card=75, effect=11,
                         targets=[[player, GRAVE, 2]], now=[player, 6, 0])
        self.cards = [dict(player=player, locate=GRAVE, index=i, face_up=True, card_id=x)
                      for i, x in enumerate((505, 610, 760))]
        self.cards.append(dict(player=player, locate=6, index=0, face_up=True, card_id=75))
        packet = dict(facts=dict(chain=[self.link]), frame=dict(board=dict(cards=self.cards)))
        s.asked = [dict(end=4, said=[packet])]
        s.pile = lambda p, z: [4+player, 8+player, 6+player]
        s.uid = lambda p, z, i: 22 if (p, z, i) == (player, 6, 0) else None
        s.card = {22:75, 4+player:505, 8+player:760, 6+player:610}.__getitem__
        work = self.work = bytearray(d.LOW)
        struct.pack_into("<2H", work, d.LIST_SEAT, 256+player, 6)
        struct.pack_into("<2H", work, d.LIST_COUNT, 1, 75)
        struct.pack_into("<HBB", work, d.LIST_FIRST, 505, 160+player, 2)
        struct.pack_into("<I", work, d.LIST_MARKS, 32+player)
        struct.pack_into("<HBB", work, SLOTS[GRAVE][player]+4, 760, 160+player, 4)
        def current():
            card, flags, index = struct.unpack_from("<HBB", work, d.LIST_FIRST)
            return dict(min=1, max=1, multi=0, items=[[card, index*2+(flags&1), GRAVE, 0, 8, 0]])
        s.e = SimpleNamespace(waiting=s.waiting, work=work, list=current)

    def test_target_in_the_promoted_slot_both_seats(self):
        for player in (0, 1):
            self.setup(player)
            want = self.work.copy()
            struct.pack_into("<HBB", want, d.LIST_FIRST, 760, 160+player, 4)
            self.assertTrue(pending.grave_target(self.s))
            self.assertEqual(self.work, want)
            self.assertFalse(pending.grave_target(self.s))
            self.assertEqual(self.work, want)

    def test_ambiguous_private_or_stale_data_cannot_write(self):
        for change in (lambda: self.s.public.locked.append(1),
                       lambda: self.link.update(state=2),
                       lambda: self.link.update(player=1),
                       lambda: self.link.update(card=92),
                       lambda: self.link.update(now=[0, 15, 0]),
                       lambda: self.link.update(targets=[]),
                       lambda: self.s.public.activating.update(effect=12),
                       lambda: self.cards[0].update(card_id=610),
                       lambda: self.cards[1].update(face_up=False),
                       lambda: self.cards.append(dict(self.cards[1], face_up=False)),
                       lambda: self.cards[-1].update(card_id=999),
                       lambda: self.cards.append(dict(self.cards[-1], card_id=999)),
                       lambda: self.cards.pop(),
                       lambda: self.s.asked[0]["said"][0]["frame"]["board"].update(counts=[[0]*18, [0]*18]),
                       lambda: self.s.asked[0].update(end=3),
                       lambda: self.s.want[0].__setitem__(2, -600),
                       lambda: self.s.want[1].__setitem__(3, 0),
                       lambda: self.s.e.__dict__.update(waiting=None),
                       lambda: self.s.__dict__.update(him=1)):
            self.setup()
            change()
            start = self.work.copy()
            self.assertFalse(pending.grave_target(self.s))
            self.assertEqual(start, self.work)

    def test_private_record_must_match_every_relevant_word_and_read_back(self):
        for offset in (d.LIST_SEAT, d.LIST_SOURCE, d.LIST_COUNT, d.LIST_KIND, d.LIST_MARKS,
                       d.LIST_FIRST, d.LIST_FIRST+2, SLOTS[GRAVE][0]+4, SLOTS[GRAVE][0]+7):
            self.setup()
            self.work[offset] ^= 1
            start = self.work.copy()
            self.assertFalse(pending.grave_target(self.s))
            self.assertEqual(start, self.work)
        self.setup()
        stale = self.s.e.list()
        self.s.e.list = lambda: stale
        start = self.work.copy()
        self.assertFalse(pending.grave_target(self.s))
        self.assertEqual(start, self.work)
        self.s.e.list = Mock(side_effect=[stale, ValueError("bad readback")])
        with self.assertRaisesRegex(ValueError, "bad readback"):
            pending.grave_target(self.s)
        self.assertEqual(start, self.work)

    def test_grave_source_is_now_banished_and_checked_before_face_query(self):
        self.setup()
        s = self.s
        s.public.activating["zone"] = GRAVE
        self.link.update(zone=GRAVE, now=[0, 17, 0])
        s.want[-1][2] = GRAVE
        self.cards[-1]["locate"] = 17
        s.uid = lambda p, z, i: 22 if (p, z, i) == (0, 17, 0) else 0
        s.up = Mock(return_value=1)
        self.link["now"][2] = self.cards[-1]["index"] = 150
        self.assertFalse(pending.grave_target(s))
        s.up.assert_not_called()
        self.link["now"][2] = self.cards[-1]["index"] = 0
        self.assertTrue(pending.grave_target(s))
        s.up.assert_called_once_with(0, 0)
