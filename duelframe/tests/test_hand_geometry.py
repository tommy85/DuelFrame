"""Cards at the ends of a large hand may have their centers outside the viewport."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from duelframe.live.focus import Suspended
from duelframe.windows.actuator import MasterDuelActuator, _hand_point, _inside_card, _hud_rectangles
from duelframe.windows.il2cpp import OwnedRef


class HandGeometry(unittest.TestCase):
    right = [(1060.5, 61.5), (1015.8, -89.3), (1119.3, -120.0), (1164.0, 30.9)]
    outer = [(969, 101), (932, -59), (1042, -84), (1079, 76)]
    neighbor = [(876, 98), (849, -56), (954, -74), (982, 80)]
    toggle = (1011, 13, 1067, 69)

    def test_outer_hand_card_center_behind_live_chain_toggle(self):
        hud, panel, button = (Mock(spec=OwnedRef) for _ in range(3))
        hud.try_get.side_effect = {"activateToggle": panel}.get
        panel.try_get.side_effect = {"button": button}.get
        with patch("duelframe.windows.actuator._vp_points", return_value=[
                (1011, 13), (1011, 69), (1067, 69), (1067, 13)]):
            self.assertEqual(_hud_rectangles(hud), (self.toggle,))
        for scale in (0.75, 1, 1.5, 2):
            w, h = int(1280 * scale), int(720 * scale)
            card = [(x * scale, y * scale) for x, y in self.outer]
            other = [(x * scale, y * scale) for x, y in self.neighbor]
            box = tuple(scale * v for v in self.toggle)
            x, y = _hand_point(card, w, h)
            self.assertTrue(box[0] <= x <= box[2] and box[1] <= y <= box[3])
            x, y = _hand_point(card, w, h, (box,))
            for dx in range(-2, 3):
                for dy in range(-2, 3):
                    self.assertLess(x + dx, box[0])
                    self.assertTrue(_inside_card(card, w, h, x + dx, y + dy))
                    self.assertFalse(_inside_card(other, w, h, x + dx, y + dy))
            self.assertEqual(_hand_point(card[::-1], w, h, (box,)), (x, y))

    def test_two_controls_can_cover_the_whole_visible_card(self):
        boxes = [(900, 0, 1015, 120), (1015, 0, 1100, 120)]
        self.assertIsNone(_hand_point(self.outer, 1280, 720, boxes))
        self.assertEqual(_hand_point(self.outer, 1280, 720, [(20, 20, 80, 80)]),
                         _hand_point(self.outer, 1280, 720))

    def test_offset_and_last_moment_recheck_exclude_the_hud(self):
        with patch.object(self, "right", self.outer):
            with patch("duelframe.windows.actuator._hud_rectangles", return_value=(self.toggle,)):
                self.press(offset=lambda: (30, 0))
                x, y = _hand_point(self.outer, 1280, 720, (self.toggle,))
                self.assertEqual(self.sent, [(50 + x, 30 + 719 - y)])
            with patch("duelframe.windows.actuator._hud_rectangles", side_effect=[(), (), (self.toggle,)]):
                with self.assertRaises(Suspended):
                    self.press()
                self.assertFalse(self.sent)

    def test_clipped_rotated_cards_on_each_side(self):
        self.assertLess(sum(y for x, y in self.right), 0)
        x, y = _hand_point(self.right, 1280, 720)
        self.assertTrue(1081 < x < 1150 and 0 < y < 31)
        for width, height in ((800, 600), (1280, 720), (2560, 1440)):
            right = [(px * width / 1280, py * height / 720) for px, py in self.right]
            left = [(width - 1 - px, py) for px, py in right]
            x, y = _hand_point(right, width, height)
            self.assertEqual(_hand_point(left, width, height), (width - 1 - x, y))
            self.assertEqual(_hand_point(right[::-1], width, height), (x, y))
        self.assertEqual(_hand_point([(-20, -10), (50, -10), (50, 90), (-20, 90)], 51, 41), (25, 20))

    def test_no_clickable_area(self):
        for points in ([], [(0, 0)] * 4, self.right[:3], [(x, y - 62) for x, y in self.right],
                       [(float("nan"), 10)] * 4, [(5, 0), (10, 0), (10, -4), (5, -4)]):
            self.assertIsNone(_hand_point(points, 1280, 720))

    def press(self, *, slot=10, uid=11, cid=100, target=38, hovered=38, moved=0, cursor=None, left=50, offset=None):
        actor = MasterDuelActuator.__new__(MasterDuelActuator)
        actor.card_offset = offset
        actor.win, actor.reader = Mock(), Mock()
        actor.win.get_client_geometry.side_effect = [(50, 30, 1280, 720)] * 3 + [(left, 30, 1280, 720)]
        actor.win.cursor_position.side_effect = lambda: cursor or actor.win.move_to.call_args.args
        self.sent = []
        def click(*, check):
            check()
            self.sent.append(actor.win.move_to.call_args.args)
        actor.win.left_click.side_effect = click
        actor._get_pointed_addr = Mock(side_effect=[38, hovered])
        actor._get_live_roots = Mock(return_value=(None,) * 4)
        actor._find_hand_button = Mock(return_value=SimpleNamespace(a=target))
        card = SimpleNamespace(index=slot, uid=uid, cid=cid)
        actor.reader.read_snapshot.return_value = SimpleNamespace(
            in_duel=True, duel_over=False, boards=[SimpleNamespace(hand=[card])])
        hand = SimpleNamespace(slot_index=10, uid=11, cid=cid)
        positions = [self.right, self.right, [(x + moved, y) for x, y in self.right]]
        with patch("duelframe.windows.actuator._vp_points", side_effect=positions), patch("time.sleep"):
            ok, error = actor._click_button(17, SimpleNamespace(a=38), "Card", [], hand=hand)
        self.assertTrue(ok, error)
        actor.win.move_to.assert_called_once()

    def test_point_is_in_client_coordinates_before_adding_window_offset(self):
        self.press()
        x, y = _hand_point(self.right, 1280, 720)
        self.assertEqual(self.sent, [(50 + x, 30 + 719 - y)])

    def test_simulation_samples_once_and_revalidates_the_shifted_pixel(self):
        offset = Mock(return_value=(2, -1))
        self.press(offset=offset)
        offset.assert_called_once_with()
        x, y = _hand_point(self.right, 1280, 720)
        self.assertEqual(self.sent, [(50 + x + 2, 30 + 719 - y + 1)])
        with self.assertRaises(Suspended):
            self.press(offset=offset, moved=-200)
        self.assertEqual(self.sent, [])

    def test_offset_outside_the_visible_card_keeps_the_proven_point(self):
        self.press(offset=lambda: (250, 100))
        x, y = _hand_point(self.right, 1280, 720)
        self.assertEqual(self.sent, [(50 + x, 30 + 719 - y)])

    def test_card_position_button_and_hover_are_all_rechecked(self):
        for changed in (dict(uid=10), dict(cid=0), dict(slot=11), dict(target=39), dict(hovered=39)):
            with self.subTest(changed=changed), self.assertRaises(RuntimeError):
                self.press(**changed)
            self.assertEqual(self.sent, [])

    def test_stale_hover_cannot_authorize_a_pixel_outside_the_current_card(self):
        for changed in (dict(moved=-200), dict(cursor=(71, 60)), dict(left=270)):
            with self.subTest(changed=changed), self.assertRaises(Suspended):
                self.press(**changed)
            self.assertEqual(self.sent, [])
