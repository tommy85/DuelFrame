"""An initializing or changing room queue cannot consume a packet twice."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from duelframe.live.events import ANSWERS, IncompleteQueue, Snapshot, entries, copy_event


class Queue:
    def __init__(self, key, ref):
        self.a, self.ref, self.version, self.ready = key, ref, 7, True
        self.array = SimpleNamespace(array_len=lambda:1, at=lambda i:self.ref)

    def get(self, name):
        return {"_size":1,"_version":self.version,"_items":self.array if self.ready else None}[name]


class Receive(unittest.TestCase):
    def setUp(self):
        recv = SimpleNamespace(a=43,get=lambda field:91)
        self.outgoing, self.incoming = Queue(1,SimpleNamespace(a=41)), Queue(2,recv)
        self.queues = {"send_queue":self.outgoing, "app_queue":self.incoming, "evlist":None}
        self.client = SimpleNamespace(a=3,get=self.queues.get)
        self.ctx = Mock()
        self.ctx.get_class.return_value.try_get.return_value = self.client
        self.ctx.validate_snapshot.return_value = True
        self.source = Snapshot()
        self.expected = [("answer",7,1), ("packet",b"payload",91)]
        for key,value in (("local_mode",lambda *args:True),
                          ("copy_event",lambda ref,sending:ref),
                          ("read_event",lambda ref,sending:self.expected[int(not sending)])):
            change = patch("duelframe.live.events."+key, value)
            change.start()
            self.addCleanup(change.stop)

    def test_missing_backing_can_be_populated_without_another_revision(self):
        self.incoming.ready = False
        self.assertEqual(self.source.poll(self.ctx), [])
        self.assertIsNone(self.source.link)
        self.assertFalse(self.source.revisions or self.source.previous or self.source.handoffs)
        self.incoming.ready = True
        self.assertEqual(self.source.poll(self.ctx), self.expected)
        self.assertEqual(self.source.poll(self.ctx), [])

    def test_torn_read_cannot_commit_the_receipt_or_the_handoff(self):
        self.ctx.validate_snapshot.return_value = False
        self.assertEqual(self.source.poll(self.ctx), [])
        self.assertFalse(self.source.revisions or self.source.previous or self.source.handoffs)
        self.ctx.validate_snapshot.return_value = True
        self.assertEqual(self.source.poll(self.ctx), self.expected)
        self.queues["evlist"] = Queue(5, self.incoming.ref)
        self.assertEqual(self.source.poll(self.ctx), [])
        self.assertFalse(self.source.handoffs)

    def test_new_link_is_not_committed_halfway(self):
        self.assertEqual(self.source.poll(self.ctx), self.expected)
        before = dict(self.source.revisions),dict(self.source.handoffs)
        self.client.a = 10
        self.incoming.ref = None
        self.assertEqual(self.source.poll(self.ctx), [])
        self.assertEqual(self.source.link, 3)
        self.assertEqual((self.source.revisions,self.source.handoffs),before)
        self.incoming.ref = SimpleNamespace(a=50, get=lambda field:95)
        self.assertEqual(self.source.poll(self.ctx), self.expected)
        self.assertEqual(self.source.link, 10)

    def test_circular_array_and_invalid_shapes(self):
        q = self.incoming
        storage = SimpleNamespace(array_len=lambda:4, at=lambda i:i)
        fields = dict(_size=3, _items=None, _array=storage, _head=3)
        q.get = fields.__getitem__
        self.assertEqual(entries(q),[3,0,1])
        fields["_size"] = 5
        with self.assertRaises(IncompleteQueue):
            entries(q)
        fields["_size"] = 16385
        with self.assertRaisesRegex(ValueError, "invalid duel queue size"):
            entries(q)

    def test_empty_new_client_does_not_erase_delivery_history(self):
        self.assertEqual(self.source.poll(self.ctx), self.expected)
        self.client.a = 10
        with patch.dict(self.queues, dict.fromkeys(self.queues)):
            self.assertEqual(self.source.poll(self.ctx), [])
        self.assertEqual(self.source.link, 3)
        self.client.a = 3
        self.assertEqual(self.source.poll(self.ctx), [])

    def test_read_errors_are_not_an_empty_queue_or_the_first_slot(self):
        def field(name):
            if name == bad:
                raise OSError("disconnected")
            return {"_size":1, "_version":1, "_array":self.incoming.array}[name]
        for bad in ("_items", "_array", "_head"):
            self.incoming.get = field
            with self.assertRaisesRegex(OSError,"disconnected"):
                self.source.poll(self.ctx)
            self.assertIsNone(self.source.link)

    def test_decode_waits_for_a_valid_snapshot(self):
        self.ctx.validate_snapshot.return_value = False
        with patch("duelframe.live.events.read_event",side_effect=ValueError("bad response")) as decode:
            self.assertEqual(self.source.poll(self.ctx), [])
            decode.assert_not_called()
            self.ctx.validate_snapshot.return_value = True
            with self.assertRaisesRegex(ValueError,"bad response"):
                self.source.poll(self.ctx)
        self.assertFalse(self.source.revisions or self.source.previous or self.source.handoffs)
        self.assertEqual(self.source.poll(self.ctx), self.expected)

    def test_missing_answer_payload_cannot_consume_a_revision(self):
        self.queues["app_queue"] = None
        fields = dict(memCmd=ANSWERS[0],memBody=None)
        self.outgoing.ref.get = fields.__getitem__
        with patch("duelframe.live.events.copy_event",copy_event):
            self.assertEqual(self.source.poll(self.ctx), [])
            self.assertFalse(self.source.revisions)
            fields["memBody"] = SimpleNamespace(a=100, array_len=lambda:1, c=SimpleNamespace(bytes=lambda a,n:b"1"))
            self.assertEqual(self.source.poll(self.ctx), self.expected[:1])
