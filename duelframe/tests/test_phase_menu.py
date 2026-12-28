"""A resolved phase action can be silent and reuse a numeric menu index."""
from types import SimpleNamespace
import unittest

from duelframe.shadow.engine import HAND, NOWHERE
from duelframe.shadow.rules import Rules


class PhaseMenu(unittest.TestCase):
    def test_new_phase_item_at_the_same_index_is_not_a_repeat(self):
        for kind in (4, 5):
            actor = Rules()
            active = [70, 16, 12, 123, 1 << 16, 0]
            expires = [70, 16, 12, 0, 4 << 16, 0]
            menu = [expires, active]
            actor.cursor, actor.him, actor.stack = 6, 0, []
            actor.e = SimpleNamespace(list=lambda:dict(items=menu))
            call = [("DuelComDoCommand", 0, NOWHERE, 0, 3)]
            self.assertFalse(actor.previous_commands(kind, 0))
            actor.stack.append(SimpleNamespace(cursor=6, why=f"WaitInput {kind} 0", n=1,
                                               ways=[call], offer=actor.offer))
            self.assertEqual(actor.previous_commands(kind, 0), [call])
            menu.pop(0)
            self.assertFalse(actor.previous_commands(kind, 0))
            actor.stack.append(SimpleNamespace(cursor=6, why=f"WaitInput {kind} 0", n=1,
                                               ways=[call], offer=actor.offer))
            self.assertEqual(actor.previous_commands(kind, 0), [call])
            active[3] += 1
            self.assertFalse(actor.previous_commands(kind, 0))

    def test_real_card_commands_are_not_phase_menu_indices(self):
        actor = Rules()
        actor.cursor, actor.him = 10, 1
        actor.e = SimpleNamespace(list=lambda:dict(items=[]))
        call = [("DuelComDoCommand", 1, HAND, 0, 3)]
        actor.stack = [SimpleNamespace(cursor=10, why="WaitInput 4 0", n=1, ways=[call], offer=((77,),))]
        self.assertEqual(actor.previous_commands(4, 0), [call])
        actor.stack.append(SimpleNamespace(cursor=10, why="mine"))
        self.assertFalse(actor.previous_commands(4, 0))
