"""A newly created Token can be asked for before a room publishes its row."""

import copy
import unittest
from types import SimpleNamespace

from duelframe.live.player import Player
from duelframe.shadow import token_placement as tokens
from duelframe.shadow.client import OutOfSync


def placement(seq, uid, card, actor=0, pos=False):
    ask = ["RunDialog", 10, 247, uid + 65536] if pos else ["WaitInput", 7, uid, -1]
    return dict(seq=seq, facts=dict(ask=ask, log=[], log_at=16, resolving=1,
        placing=dict(card=card, at=None, seen=False),
        chain=[dict(player=actor, zone=13, card=23, state=1, number=1, effect=11)]),
        frame=dict(window=ask[0], subtype=ask[1], board=dict(my_player=actor, turn=1, phase=2)))


class NewToken(unittest.TestCase):
    def setUp(self):
        self.shadow = SimpleNamespace(room=True, me=0, e=SimpleNamespace(dealt=[60, 55]))
        self.name = min(tokens.token_names())
        self.seen = placement(42, 122, 0)
        self.local = placement(42, 122, self.name)
        self.player = object.__new__(Player)
        self.proof = dict(seq=42, generated_token=self.name)
        self.player.follower = SimpleNamespace(got=self.proof)

    def test_both_seats_and_both_kinds_of_window(self):
        for side in (0, 1):
            self.shadow.me = side
            for pos in (True, False):
                q = placement(42, 122+side, 0, side, pos)
                local = placement(42, 122+side, self.name, side, pos)
                self.assertEqual(tokens.generated(self.shadow, local, q), self.name)
                before = copy.deepcopy(q)
                self.assertEqual(self.player.name_token(q, True), local)
                self.assertEqual(q, before)

    def test_no_regular_card_opponent_or_ordinary_deck_instance(self):
        for card, uid in ((0,122), (1,122), (self.name,120), (self.name,123), (self.name,0)):
            self.assertIsNone(tokens.generated(self.shadow, placement(42,uid,card), placement(42,uid,0)))
        for key, value in (("at",[0,13,0]), ("seen",True), ("card",self.name)):
            q = copy.deepcopy(self.seen)
            q["facts"]["placing"][key] = value
            self.assertIsNone(tokens.generated(self.shadow,self.local,q))
        for key, value in (("state",2), ("player",1), ("number",2), ("effect",12), ("card",0)):
            q = copy.deepcopy(self.seen)
            q["facts"]["chain"][0][key] = value
            self.assertIsNone(tokens.generated(self.shadow,self.local,q))
        self.assertIsNone(tokens.generated(self.shadow,self.local,placement(42,124,0)))

    def test_one_immediate_position_only(self):
        q = placement(43, 122, 0, pos=True)
        self.player.name_token(self.seen, True)
        self.assertEqual(self.player.name_token(q, False), placement(43,122,self.name,pos=True))
        self.assertIs(self.player.name_token(q, False), q)
        self.player.name_token(self.seen, True)
        q["facts"]["log"] = [["ChainEnd",0,0,0,0]]
        self.assertIs(self.player.name_token(q, False), q)
        self.player.name_token(self.seen, True)
        with self.assertRaises(ValueError):
            self.player.name_token(placement(43,124,0,pos=True), False)

    def test_must_be_the_immediately_adjacent_step_at_the_same_link(self):
        for change in ("seq", "offset", "source", "active", "intervening"):
            q = placement(43, 122, 0, pos=True)
            self.player.name_token(self.seen, True)
            if change == "seq":
                q["seq"] += 60
            elif change == "offset":
                q["facts"]["log_at"] += 1
            elif change == "intervening":
                self.player.owed = []
                self.player.hears({}, False)
            else:
                chain = q["facts"]["chain"]
                if change == "source":
                    chain[0]["zone"] = 16
                else:
                    chain.append(dict(chain[0], number=2))
                with self.assertRaises(ValueError):
                    self.player.name_token(q, False)
                continue
            self.assertIs(self.player.name_token(q, False), q)
        self.seen["facts"]["log"].append(["CardHappen",0,0,0,0])
        self.player.name_token(self.seen, True)
        q = placement(43, 122, 0, pos=True)
        q["facts"]["log_at"] += 1
        self.assertEqual(self.player.name_token(q, False)["facts"]["placing"]["card"], self.name)

    def test_different_or_unverified_predictions_are_rejected(self):
        for update in (dict(seq=41), dict(behind="lost"), dict(differs=[1]), dict(landed="rebuilt")):
            self.player.follower.got = dict(self.proof, **update)
            with self.assertRaises(OutOfSync):
                self.player.name_token(self.seen, True)
        self.player.follower.got = {}
        self.assertIs(self.player.name_token(self.seen, True), self.seen)
