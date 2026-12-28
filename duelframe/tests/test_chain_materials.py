"""An active source that was not revealed cannot be a visible hand material."""
import collections
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from duelframe.shadow.base import GRAVE, HAND
from duelframe.shadow.ledger import Ledger
from duelframe.shadow.shadow import Shadow


class HandMaterial(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        b = s.book = Ledger(lambda *_: True)
        s.him, s.me, s.next, s.stats = 0, 1, 0, collections.Counter()
        self.have = [10, 12, 14, 16]
        self.want = self.have.copy()
        self.stays = [b.new(0) for _ in self.have]
        b.learn(self.stays[0], 50)
        b.learn(self.stays[1], 60)
        after = b.mix(1, self.stays)
        self.after = after
        b.learn(after[0], 50)
        b.learn(after[1], 60)
        b.about = [self.stays[0], 0, after[0], after[1]]
        s.uids, s.excluded = [10, 0, 0, 0], {}
        s.want = [["CardMove", 0, 16392, 26, 50], ["HandShuffle", 0, 0, 0, 0],
                  ["CardMove", 0, 26, 16416, 50], ["CardMove", 0, 90, 16480, 60]]
        s.owner = lambda w: self.have[w-1]
        s.card = {10: 50, 12: 60, 14: 200, 16: 200}.__getitem__
        s.loose = lambda u: u in (14, 16)
        s.e = Mock(return_value=0)
        s.name = Mock()
        link = dict(player=0, zone=4, card=50, number=1, effect=12)
        s.public = SimpleNamespace(chain=[dict(link, uid=10, state=0, targets=[])])
        self.cards = [dict(player=0, locate=GRAVE, index=k, card_id=c, face_up=True)
                      for k, c in enumerate((50, 60))]
        self.link = dict(link, now=None, state=2)
        s.asked = [dict(end=4, said=[dict(facts=dict(chain=[self.link]), frame=dict(board=dict(cards=self.cards)))])]

    def bind(self):
        self.s.hidden_chain_source(0, 0, self.have, self.want)

    def test_all_other_public_sources_and_materials_stay_put(self):
        self.bind()
        self.assertIn(self.want[0], (14, 16))
        self.assertEqual(self.want[1], 12)
        self.assertNotEqual(self.want[0], 10)
        self.assertEqual(sorted(self.want), self.have)
        self.s.name.assert_called_once_with(self.want[0], 50)
        self.assertEqual(self.s.book.excluded, {self.after[0]: {self.stays[0]}})
        self.assertTrue(all(self.s.book.sound(w) for w in self.s.book.ways))
        self.bind()
        self.s.name.assert_called_once()

    def test_only_a_proven_return_and_face_up_grave_exit_are_evidence(self):
        s = self.s
        for row, field, value in ((0, 2, 16390), (0, 3, 28), (0, 4, 51), (2, 3, 32)):
            with self.subTest(row=row, field=field, value=value):
                old = s.want[row][field]
                s.want[row][field] = value
                self.bind()
                s.want[row][field] = old
                self.assertEqual(self.have, self.want)
        s.uids[0] = 12
        self.bind()
        s.uids[0] = 10
        s.book.about[0] = self.stays[1]
        self.bind()
        s.book.about[0] = self.stays[0]
        s.asked[0]["said"][0]["facts"]["hand"] = [[0, 50]]
        self.bind()
        self.assertFalse(s.book.excluded)
        self.assertEqual(self.have, self.want)
        s.name.assert_not_called()

    def test_exclusions_and_existing_chain_targets_are_not_reassigned(self):
        s = self.s
        targets = s.public.chain[0]["targets"]
        s.excluded = {(2, 14): {50}, (2, 16): {50}}
        self.bind()
        del s.excluded[2, 14]
        targets.append(dict(uid=14, slot=[0, HAND, 2]))
        self.bind()
        self.assertFalse(s.book.excluded)
        self.assertEqual(self.have, self.want)
        s.name.assert_not_called()
        del s.excluded[2, 16]
        self.bind()
        self.assertEqual(self.want, [16, 12, 14, 10])
        s.name.assert_called_once_with(16, 50)

    def test_no_reported_displacement_or_no_unbound_copy(self):
        for changes in (dict(now=[0, GRAVE, 0]), dict(number=2), dict(state=0), dict(card=51)):
            with self.subTest(changes=changes), unittest.mock.patch.dict(self.link, changes):
                self.bind()
                self.assertEqual(self.have, self.want)
        self.link.pop("now")
        self.bind()
        self.link["now"] = None
        self.cards[0]["face_up"] = False
        self.bind()
        self.cards[0]["face_up"] = True
        self.s.e.return_value = 1
        self.bind()
        self.s.e.return_value = 0
        self.s.loose = lambda u: False
        self.bind()
        self.assertFalse(self.s.book.excluded)
        self.assertEqual(self.have, self.want)
        self.s.name.assert_not_called()
