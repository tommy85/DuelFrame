"""Only the original, eligible copy can start a chain after the hand is shuffled."""
from collections import Counter
from types import SimpleNamespace
import unittest

from duelframe.shadow.ledger import HAND, Ledger
from duelframe.shadow.shadow import Shadow


class HandCommands(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.me, s.cursor, s.stats = 1, 4, Counter()
        s.want = [None, None, None, ["HandShuffle", 1, 0, 0, 0]]
        s.book = Ledger(lambda *_: True)
        old = [s.book.new(i) for i in range(3)]
        self.names = {7: 99, 9: 55, 11: 99}
        for stay, card in zip(old, self.names.values()):
            s.book.learn(stay, card)
        self.mixed = s.book.mix(3, old)
        self.hand = list(self.names)
        s.pile = lambda p, z: list(self.hand)
        s.owner = lambda way: (0, 7, 9, 11)[way]
        s.card = self.names.get
        self.masks, self.faces = {7: 2, 9: 2, 11: 10}, {}
        def engine(what, player, zone, i):
            self.assertEqual((player, zone), (s.me, HAND))
            self.assertIn(what, ("DuelComGetCommandMask", "DuelGetCardFace"))
            return (self.masks if what == "DuelComGetCommandMask" else self.faces).get(self.hand[i], 0)
        s.e = engine
        def exchange(p, z, i, j):
            self.assertEqual((p, z), (s.me, HAND))
            self.hand[i], self.hand[j] = self.hand[j], self.hand[i]
        s.exchange = exchange
        self.choice = dict(api="command", args=[1, HAND, 0, 3], card_id=99)
        self.board = dict(my_player=1, cards=[dict(player=1, locate=HAND, index=k, face_up=False, card_id=name)
                                              for k, name in enumerate(self.names.values())])
        s.public = SimpleNamespace(chain=[], activating=None)
        s.waiting = ("WaitInput", 4, 0, 2, 1)
        self.request = dict(facts=dict(ask=list(s.waiting[:4]), chain=[]),
                            frame=dict(window="WaitInput", subtype=4, board=self.board,
                                       choices=[self.choice, dict(api="pass", args=[], card_id=0)]))

    def test_exact_command_aligns_the_engine_and_ledger_once(self):
        for _ in range(2):
            self.s.own_hand_commands(self.request)
            self.assertEqual(self.hand, [11, 9, 7])
            self.assertEqual([self.s.book.of[x] for x in self.mixed], [3, 2, 1])
            self.assertEqual(self.s.book.crossed, [])
            self.assertEqual(self.s.stats["hand copies identified by timing commands"], 1)

    def test_more_than_a_slot_difference_is_not_a_binding(self):
        self.masks[11] |= 1 << 5
        self.unchanged()
        self.masks[11] = 2
        self.unchanged()

    def test_a_shuffle_of_the_other_hand_or_an_earlier_event_is_not_enough(self):
        self.s.want[-1] = ["HandShuffle", 0, 0, 0, 0]
        self.unchanged()
        self.s.want.append(["ChainEnd", 0, 0, 1, 99])
        self.s.want[-2][1], self.s.cursor = 1, 5
        self.unchanged()

    def test_a_known_face_or_a_contradictory_identity_wins(self):
        self.faces[7] = 1
        self.unchanged()
        self.faces.clear()
        self.choice["card_id"] = 55
        self.unchanged()
        self.choice["card_id"] = 99
        self.s.owner = lambda _: 0
        self.unchanged()

    def test_a_third_copy_is_ambiguous(self):
        self.names[9] = self.board["cards"][1]["card_id"] = 99
        for stay in self.s.book.ways[2]:
            self.s.book.name[stay] = 99
        self.unchanged()

    def test_chain_sources_targets_and_public_disclosures_are_preserved(self):
        self.s.public.chain = [dict(number=1, uid=7, card=99, targets=[])]
        self.request["facts"]["chain"] = [dict(number=1, card=99, now=[1, HAND, 0])]
        self.unchanged()
        self.s.public.chain = [dict(number=1, uid=9, card=55, targets=[dict(uid=11, slot=[1, HAND, 2])])]
        self.unchanged()
        self.s.public.chain = self.request["facts"]["chain"] = []
        self.s.public.activating = dict(uid=7)
        self.unchanged()
        self.s.public.activating = None
        self.board["cards"][0]["face_up"] = True
        self.unchanged()
        self.board["cards"][0].update(face_up=False, card_id=55)
        self.unchanged()

    def test_unrelated_timing_callback_is_not_a_binding(self):
        self.s.waiting = ("WaitInput", 5, 0, 2, 1)
        self.unchanged()

    def unchanged(self):
        self.s.own_hand_commands(self.request)
        self.assertEqual(self.hand, [7, 9, 11])
        self.assertEqual([self.s.book.of[x] for x in self.mixed], [1, 2, 3])
        self.assertEqual(self.s.book.crossed, [])
        self.assertFalse(self.s.stats)
