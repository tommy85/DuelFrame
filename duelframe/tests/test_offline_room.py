"""The two offline seats use the same per-duel deck handoff as the desktop."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from duelframe import Cards
from duelframe.live.session import Service
from duelframe.shadow.client import OutOfSync
from tools.mf_runtime_md_engine import room_decision, room_request, room_service


class OfflineRoom(unittest.TestCase):
    def setUp(self):
        self.cards = Cards.load()
        values = list(self.cards.md)
        self.decks = [
            {"m": {"ids": values[i:i+40][::-1]}, "e": {"ids": values[i+40:i+45]},
             "s": {"ids": []}, "private": "server-only"} for i in (0, 50)
        ]
        self.sent = []

        def post(client, path, data):
            self.sent.append((client.address.port, path, data))
            if path == "/v1/deck":
                return dict(accepted=True, deck_key=data["deck_key"])
            return dict(duel=data["duel"], seq=data["seq"], index=None)

        network = patch.object(Service, "_post", post)
        network.start()
        self.addCleanup(network.stop)

    def message(self, side, seq):
        return dict(duel=str(side), seq=seq, armed=False, deck_key=self.cards.md_key(self.decks[side]),
                    frame=dict(board=dict(my_player=side)))

    def test_same_deck_does_not_allow_swapping_observers(self):
        keys = [self.cards.md_key(self.decks[0])] * 2
        said = self.message(0, 1)
        with self.assertRaises(ValueError):
            room_request(SimpleNamespace(me=1), said, keys)
        self.assertEqual(room_request(SimpleNamespace(me=0), said, keys), said)

    def test_invalid_or_missing_decisions_keep_the_original_pending_frame(self):
        seat = SimpleNamespace(me=1)
        said = self.message(1, 2)
        said["armed"] = True
        said["frame"]["choices"] = [{"api": "list", "args": [0]}]
        error = OutOfSync("missing response")
        for answer in (None, True, -1, 1, error):
            write = Mock()
            ask = Mock(side_effect=[answer])
            with self.subTest(answer=answer), self.assertRaises(OutOfSync if answer is error else ValueError):
                room_decision(ask, seat, said, write)
            ask.assert_called_once_with(seat, said)
            write.assert_called_once()
            self.assertEqual(write.call_args.kwargs["seat"], 1)
            self.assertIs(write.call_args.kwargs["pending"], said)
            self.assertTrue(write.call_args.kwargs["failed"])
        write = Mock()
        self.assertEqual(room_decision(Mock(return_value=0), seat, said, write), 0)
        write.assert_not_called()

    @patch("duelframe.live.diagnose.server", return_value=dict(game_decks=True))
    def test_only_the_unordered_own_deck_is_sent_on_the_opening_frame(self, ready):
        ports = [9010, 9011]
        ask = room_service(ports, self.decks)
        self.assertEqual(ready.call_count, 2)
        for i, (port, path, data) in enumerate(self.sent):
            self.assertEqual((port, path), (ports[i], "/v1/deck"))
            self.assertEqual(data["deck_key"], self.cards.md_key(self.decks[i]))
            self.assertEqual(data["own_deck"], {
                name: sorted(self.cards.deck(self.cards.md[x] for x in self.decks[i][zone]["ids"]))
                for name, zone in (("main", "m"), ("extra", "e"))
            })
        self.assertEqual(len(self.sent), 2)
        for seq in (1, 2):
            for side in (1, 0):
                request = self.message(side, seq)
                ask(request)
                port, path, sent = self.sent[-1]
                self.assertEqual((port, path), (ports[side], "/v1/frame"))
                self.assertNotIn("own_deck", request)
                expected = dict(request, own_deck=self.sent[side][2]["own_deck"]) if seq == 1 else request
                self.assertEqual(sent, expected)

    @patch("duelframe.live.diagnose.server", return_value=dict(game_decks=False, ready=True))
    def test_registered_room_uses_the_deck_key_and_rejects_inconsistent_seats(self, ready):
        ask = room_service([9010, 9010], self.decks)
        self.assertFalse(self.sent)
        for side in (-1, 1, True, 2):
            msg = self.message(0, 1)
            msg["frame"]["board"]["my_player"] = side
            with self.subTest(side=side), self.assertRaises(ValueError):
                ask(msg)
        self.assertFalse(self.sent)
        ask(self.message(0, 1))
        self.assertEqual(self.sent, [(9010, "/v1/frame", self.message(0, 1))])
