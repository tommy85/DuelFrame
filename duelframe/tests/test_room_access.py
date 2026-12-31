"""Check the Room boundary over loopback without a game, an account or a model."""

import os
import secrets
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

from duelframe import Cards, catalog
from duelframe.room.seat import Seat
from duelframe.live.activity import failure_code
from duelframe.live.diagnose import server
from duelframe.live.session import Service
from duelframe.room import access
from duelframe.room.server import lobby, rooms, serve


class RoomAccess(unittest.TestCase):
    def setUp(self):
        self.key = secrets.token_urlsafe(32)
        self.host = Mock(database=b"local cards")
        self.host.ready.return_value = dict(service="duelframe.room", sdk="1.9", ready=True,
                                            table_id=catalog.current().id)
        self.host.frame.return_value = dict(duel="current", seq=1, index=0)
        self.host.call.return_value = dict(accepted=True)
        self.endpoint = self.start(key=self.key)
        self.url = "http://127.0.0.1:" + str(self.endpoint)

    def start(self, **options):
        listener = lobby(self.host, port=0, **options)
        thread = threading.Thread(target=listener.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(listener.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(listener.shutdown)
        return listener.server_port

    def request(self, path, key=None, method="GET", *, port=None, body=b"", expect=False):
        client = HTTPConnection("127.0.0.1", port or self.endpoint, timeout=3)
        try:
            headers = {} if key is None else access.headers(key)
            if expect:
                headers["Expect"] = "100-continue"
            client.request(method, path, body, headers)
            response = client.getresponse()
            payload = response.read()
            self.assertNotIn(self.key.encode(), payload)
            return response.status
        finally:
            client.close()

    def test_reject_before_tables_json_body_deck_or_model(self):
        for key in (None, access.DEFAULT_KEY, secrets.token_urlsafe()):
            for path in ("/v1/ready", "/v1/deck", "/v1/frame", "/api/enter", "/files/cards.cdb.gz"):
                method = "GET" if path.endswith(("ready", ".gz")) else "POST"
                self.assertEqual(self.request(path, key, method, body=b"{", expect=method=="POST"), 401)
        self.host.ready.assert_not_called()
        self.host.frame.assert_not_called()
        self.host.call.assert_not_called()

    def test_private_key_authorizes_only_the_desktop_protocol(self):
        self.assertTrue(server(self.url, key=self.key)["ready"])
        session = Service(self.url, key=self.key)
        self.assertEqual(session._post("/v1/deck", {}), dict(accepted=True))
        self.assertEqual(session(dict(duel="current", seq=1, armed=True, frame=dict(choices=[{}]))), 0)
        self.assertEqual(self.request("/api/enter", self.key, "POST"), 404)
        self.assertEqual(self.request("/api/ready", self.key), 404)
        self.assertEqual(self.request("/files/cards.cdb.gz", self.key), 404)
        self.host.frame.assert_called_once()
        self.host.call.assert_called_once()
        self.assertNotIn(self.key, str(self.host.method_calls))

    def test_lobby_is_local_and_cannot_start_a_game_via_its_worker_port(self):
        local = self.start(sdk_only=True)
        self.assertEqual(self.request("/api/ready", port=local), 200)
        self.assertEqual(self.request("/files/cards.cdb.gz", port=local), 200)
        for key in (None, access.DEFAULT_KEY, self.key):
            self.assertEqual(self.request("/v1/frame", key, "POST", port=local), 404)
        self.host.frame.assert_not_called()
        with self.assertRaises(ValueError):
            rooms(self.host, "0.0.0.0")
        with self.assertRaises(ValueError):
            lobby(self.host, "0.0.0.0", 0, sdk_only=True)
        for key in (None, access.DEFAULT_KEY, ""):
            with self.assertRaises(access.AccessError):
                lobby(self.host, "0.0.0.0", 0, key=key)

    def test_default_is_local_and_works_without_configuration(self):
        port = self.start()
        self.assertTrue(server("http://127.0.0.1:" + str(port))["ready"])
        self.assertEqual(self.request("/v1/ready", port=port), 401)
        self.assertEqual(self.request("/api/ready", port=port), 200)
        for key in (None, access.DEFAULT_KEY):
            with self.assertRaises(access.AccessError):
                Service("https://room.example.org", key=key)
        with self.assertRaises(access.AccessError):
            Service("http://room.example.org", key=self.key)
        Service("https://room.example.org", key=self.key)
        Service("http://192.168.3.4:19441", key=self.key)

    def test_wrong_key_stops_both_check_and_play_without_echoing_secrets(self):
        wrong = secrets.token_urlsafe()
        client = Service(self.url, key=wrong)
        for action in (lambda: server(self.url, key=wrong),
                       lambda: client._post("/v1/deck", {}),
                       lambda: client._post("/v1/frame", dict(armed=False)),
                       lambda: client.prepare("https://room.example.org", {})):
            with self.assertRaises(access.AccessError) as error:
                action()
            self.assertNotIn(wrong, str(error.exception))
            self.assertEqual(failure_code(error.exception), "access")
        self.host.frame.assert_not_called()
        self.host.ready.assert_not_called()
        self.host.call.assert_not_called()

    def test_custom_key_uses_distinct_listeners_even_behind_local_proxy(self):
        logs = []
        def worker(url):
            address = urlsplit(url)
            self.assertEqual(address.hostname, "127.0.0.1")
            self.assertEqual(self.request("/api/ready", port=address.port), 200)
            self.assertEqual(self.request("/v1/ready", self.key, port=address.port), 404)
            public = urlsplit(logs[0].split()[5]).port
            self.assertNotEqual(address.port, public)
            self.assertEqual(self.request("/v1/ready", self.key, port=public), 200)
            self.assertEqual(self.request("/v1/ready", port=public), 401)
            return 17

        self.assertEqual(serve(None, port=0, run=worker, key=self.key, log=logs.append), 17)
        self.assertNotIn(self.key, str(logs))

    def test_key_file_environment_and_opaque_header(self):
        with TemporaryDirectory() as directory, patch.dict(os.environ, {access.KEY_ENV: self.key}):
            from duelframe.regression import worker_environment
            self.assertNotIn(access.KEY_ENV, access.child_environment())
            self.assertNotIn(access.KEY_ENV, worker_environment(False))
            self.assertEqual(access.read_key(), self.key)
            self.assertNotIn(access.KEY_ENV, os.environ)
            path = Path(directory) / "room.key"
            with self.assertRaises(access.AccessError):
                access.read_key(path)
            for data in (b"", b"\xff", b"bad token", b"a\nb", b"a"*513):
                path.write_bytes(data)
                with self.assertRaises(access.AccessError):
                    access.read_key(path)
            path.write_bytes(self.key.encode() + b"\r\n")
            self.assertEqual(access.read_key(path), self.key)
        value = access.headers(self.key)["Authorization"]
        self.assertFalse(access.accepts([value, value], self.key))
        self.assertFalse(access.accepts(["Bearer \u00ff"], self.key))
        self.assertFalse(access.accepts(["Basic " + self.key], self.key))
        self.assertTrue(access.accepts([value], self.key))

    def test_null_fields_are_not_a_departure_but_partial_reference_is_invalid(self):
        seat = Seat(Cards.load(), [])
        for data in ({}, dict(log_at=None, entry=None)):
            seat.settle([dict(name="CardMove", **data)])
        self.assertEqual(seat.standing.departures, {})
        for data in (dict(log_at=0), dict(entry=2), dict(log_at=None, entry=2), dict(log_at=0, entry=False)):
            with self.assertRaisesRegex(ValueError, "invalid public departure"):
                seat.settle([dict(name="CardMove", **data)])
        seat.settle([dict(name="CardMove", log_at=0, entry=2)])
        self.assertEqual(seat.standing.departures, {0: 2})

    def test_retired_mode_cannot_open_a_desktop_lease(self):
        from duelframe.live.link import Link
        with TemporaryDirectory() as root:
            for output in ("mouse", "engine"):
                with self.assertRaises(ValueError):
                    Link(13, "solo", output, Path(root))
