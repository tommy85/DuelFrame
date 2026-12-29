"""A local hand-target receipt uses the currently revealed instance."""
import unittest
from unittest.mock import Mock

from duelframe.live.direct import command
from duelframe.shadow.client import OutOfSync


class HandTargets(unittest.TestCase):
    def setUp(self):
        self.flags = {"DuelGetCardNum": 3, "DuelGetHandCardOpen": 1, "DuelComGetCommandMask": 4096}
        self.room = Mock(me=0, side_effect=lambda name, *args: self.flags[name])
        self.room.at.return_value = 73
        self.room.card.return_value = 310
        self.row = dict(api="target", args=[1, 13, 2, 12], card_id=310)
        self.ask = ("WaitInput", 8, 6, 0)

    def test_local_envelope_carries_the_uid_without_changing_the_sdk_choice(self):
        out = command(self.room, 7, self.ask, self.row)
        self.assertEqual(out, dict(seq=7, view="WaitInput", a=8, b=6, c=0, row=self.row, hand_uid=73))
        self.assertNotIn("hand_uid", self.row)
        self.room.at.assert_called_once_with(1, 13, 2)
        self.room.card.assert_called_once_with(73)

    def test_no_queries_of_unrevealed_or_unavailable_names(self):
        for field, value in (("DuelGetCardNum", 2), ("DuelGetHandCardOpen", 0), ("DuelComGetCommandMask", 2)):
            before, self.flags[field] = self.flags[field], value
            with self.assertRaises(OutOfSync):
                command(self.room, 7, self.ask, self.row)
            self.flags[field] = before
            self.room.at.assert_not_called()
            self.room.card.assert_not_called()

    def test_no_binding_to_another_card_or_window(self):
        self.room.card.return_value = 401
        with self.assertRaises(OutOfSync):
            command(self.room, 7, self.ask, self.row)
        with self.assertRaises(OutOfSync):
            command(self.room, 7, ("WaitInput", 7, 6, 0), self.row)

    def test_own_hand_and_field_keep_the_original_protocol(self):
        for p,z in ((0,13),(0,3),(1,5)):
            row = dict(self.row, args=[p,z,0,12])
            self.assertEqual(command(self.room, 7, self.ask, row),
                             dict(seq=7,view="WaitInput",a=8,b=6,c=0,row=row))
        self.room.assert_not_called()
