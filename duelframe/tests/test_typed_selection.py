"""Matching native SelectSubGroup prompts from two public field positions."""
from types import SimpleNamespace
import unittest

from duelframe.cards import Cards
from duelframe.room import wire
from duelframe.room.ask import Question, typed_group


class SameType(unittest.TestCase):
    def setUp(self):
        self.cards = Cards.load()
        self.link = dict(card=22997, number=1, player=0, zone=12)
        self.facts = dict(chain=[self.link], resolving=1, said=dict(text=58))
        self.data = dict(prompt="WaitInput", subtype=8, me=0, selection=None,
                         cards=[dict(player=0, locate=7, index=0, card_id=22998, face_up=True)],
                         actions=[dict(api="target", args=[0, 7, 0, 12], card_id=22998)])

    def test_requires_the_resolving_link_own_targets_and_the_matching_instruction(self):
        self.assertEqual(typed_group(self.data, self.facts, self.cards), (3, 504))
        self.assertIsNone(typed_group(self.data, dict(self.facts, resolving=2), self.cards))
        self.assertIsNone(typed_group(self.data, dict(self.facts, said=dict(text=1)), self.cards))
        self.assertIsNone(typed_group(dict(self.data, me=1), self.facts, self.cards))
        self.assertEqual(typed_group(dict(self.data, joined=[]), dict(self.facts, said=dict(text=275)), self.cards),
                         (3, 504))
        self.assertIsNone(typed_group(dict(self.data, prompt="RunList"), self.facts, self.cards))
        self.data["cards"][0]["face_up"] = False
        with self.assertRaisesRegex(ValueError, "face-up"):
            typed_group(self.data, self.facts, self.cards)

    def question(self, fresh, earlier):
        q = Question.__new__(Question)
        q.now = SimpleNamespace(data=dict(self.data, typed_group=(3, 504)), pendulum=None, chosen=())
        q.convert = SimpleNamespace(going=bool(earlier), limit=False,
                                    picks=[(0, x[0], (x[1], 7+x[3], 0)) for x in earlier])
        q.ops, q.leave, q.finish, q.me = [0]*len(fresh), None, None, 0
        q.messages = []
        q.places = {((0, 7+x[3], 0), x[0]): x[1:] for x in earlier}
        q.tell = SimpleNamespace(cards=self.cards)
        q.listing = lambda rows: [fresh[i] for i in rows]
        q.read = q.cards()
        return q

    def test_three_native_prompts_including_the_single_remaining_card(self):
        expected = [
            "1a0000000303038b391300000800058b391300000802058b3913000008040500",
            "1a0000000303028b391300000802058b39130000080405018b39130000080005",
            "1a0000000303018b39130000080405028b391300000800058b39130000080205",
        ]
        all_cards = [(1259915, 0, 8, i, 5) for i in (0, 2, 4)]
        for i, msg in enumerate(expected):
            q = self.question(all_cards[i:][::-1], all_cards[:i])
            self.assertEqual(q.messages, ([bytes.fromhex("020300f8010000")] if not i else []) + [bytes.fromhex(msg)])
            self.assertEqual(q.read(b"\x01\x00"), (2-i, ()))
            with self.assertRaises(ValueError):
                q.read(b"\xff" * 4)
            with self.assertRaises(ValueError):
                q.read(bytes([1, 3-i]))

    def test_mixed_types_start_with_the_hand_and_answer_the_original_md_row(self):
        fresh = [(1259915, 0, 8, i, 5) for i in (2, 3, 4)] + [
            (0x02fec525, 0, 4, 0, 1), (0x016c04cb, 0, 4, 4, 1)]
        fresh.extend((code, 0, 2, slot, 10) for slot, code in
                     enumerate((0x05be1c60, 14558127, 0x02fec525, 97268402, 0x02fec525)))
        q = self.question(fresh, [])
        self.assertEqual(q.messages[-1].hex(), "1a00000003030a601cbe050002000aaf23de000002010a25c5fe020002020a"
                         "b232cc050002030a25c5fe020002040a25c5fe0200040001cb046c0100040401"
                         "8b391300000802058b391300000803058b3913000008040500")
        self.assertEqual(q.read(bytes([1, 7])), (0, ()))
        self.assertEqual(q.read(bytes([1, 1])), (6, ()))

    def test_incomplete_group_cannot_be_submitted(self):
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.question([(1259915, 0, wire.SZONE, 1, wire.OPEN)], [])

    def test_reverse_order_and_overlapping_groups(self):
        a, b, c = [(1259915, 0, wire.SZONE, i, wire.OPEN) for i in (0, 2, 4)]
        q = self.question([b], [c, a])
        self.assertEqual(q.messages[-1].hex(), "1a0000000303018b39130000080205028b391300000800058b39130000080405")
        for rows, earlier in (([a, b], [a]), ([b, b, c], []), ([a], [b, b])):
            with self.assertRaisesRegex(ValueError, "repeated"):
                self.question(rows, earlier)
