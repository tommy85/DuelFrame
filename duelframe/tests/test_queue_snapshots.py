"""An initializing or changing room queue cannot consume a packet twice."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from duelframe.live.events import ANSWERS, ROOM, Events, IncompleteQueue, RoomEnded, Snapshot, entries, copy_event, local_mode
from duelframe.windows.il2cpp import FieldsUnavailable, OwnedContext, SnapshotAddressError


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
        self.ctx.get_class.return_value.get.return_value = self.client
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
        self.assertEqual(self.source.stage,"publishing_app_queue")
        self.assertIsNone(self.source.link)
        self.assertFalse(self.source.revisions or self.source.previous or self.source.handoffs)
        self.incoming.ready = True
        self.assertEqual(self.source.poll(self.ctx), self.expected)
        self.assertEqual(self.source.stage,"received")
        self.assertEqual(self.source.poll(self.ctx), [])

    def test_a_retired_scene_does_not_mark_a_new_queue_as_consumed(self):
        field = self.ctx.get_class.return_value.get
        self.ctx.invalid_address = True
        field.side_effect = SnapshotAddressError("stale")
        self.assertEqual(self.source.poll(self.ctx),[])
        self.assertIsNone(self.source.link)
        self.assertFalse(self.source.revisions or self.source.previous or self.source.handoffs or self.ctx.hot)
        self.assertEqual(self.source.stage,"unreadable_snapshot")
        self.ctx.invalid_address = False
        field.side_effect = None
        self.assertEqual(self.source.poll(self.ctx),self.expected)
        self.assertEqual(self.source.poll(self.ctx),[])

    def test_unpublished_enum_fields_use_the_declared_storage_without_a_null_read(self):
        ctx = OwnedContext.__new__(OwnedContext)
        ctx.fields_cache = {}
        ctx.begin_snapshot = Mock()
        ctx.invalid_address = False
        ctx.u16 = lambda a: 3
        ctx.ptr = Mock(side_effect={100128:0,100088:200000,100064:300000}.__getitem__)
        ctx.type_class = lambda a:100000
        ctx.name = lambda k:"System.Enum" if k == 200000 else None
        ctx.u32 = lambda a:{90008:17,300040:8}[a] << 16
        ctx.i32 = Mock(return_value=ROOM)
        self.assertEqual(ctx.decode(80000,90000),ROOM)
        ctx.i32.assert_called_once_with(80000)
        self.assertFalse(ctx.fields_cache or ctx.invalid_address)
        ctx.name = lambda k:"Other"
        with self.assertRaises(FieldsUnavailable):
            ctx.decode(80000,90000)
        ctx.get_fields = Mock(side_effect=OSError("disconnected"))
        with self.assertRaises(OSError):
            ctx.decode(80000,90000)
        ctx.i32.assert_called_once()
    def test_waiting_states_are_distinct_from_an_empty_or_changed_snapshot(self):
        with patch("duelframe.live.events.local_mode",return_value=False):
            self.source.poll(self.ctx)
            self.assertEqual(self.source.stage,"waiting_mode")
        self.ctx.get_class.return_value.get.return_value = None
        self.source.poll(self.ctx)
        self.assertEqual(self.source.stage,"waiting_client")
        self.ctx.get_class.return_value.get.return_value = self.client
        with patch.dict(self.queues,dict.fromkeys(self.queues)):
            self.source.poll(self.ctx)
            self.assertEqual(self.source.stage,"waiting_queues")
        self.ctx.validate_snapshot.return_value = False
        self.source.poll(self.ctx)
        self.assertEqual(self.source.stage,"changed_snapshot")
        self.ctx.invalid_address = True
        self.source.poll(self.ctx)
        self.assertEqual(self.source.stage,"unreadable_snapshot")
        self.assertFalse(self.source.revisions)

    def test_reader_updates_cannot_invent_or_consume_a_packet(self):
        net = Events(None,SimpleNamespace(exists=lambda:False))
        net.opening_log = Mock()
        for n in (4,12):
            net.pending.put(("reader","waiting_client",n,0))
        net.pump()
        net.opening_log.assert_called_once_with("reader state",dict(stage="waiting_client",checks=4,polls=0))
        self.assertEqual(net.counts["opening_checks"],12)
        self.assertFalse(net.items)
        net.pending.put(("reader","received",23,2))
        net.pending.put(("packet",b"test",17))
        net.pump()
        self.assertEqual(list(net.items),[("packet",b"test",17)])
        self.assertEqual(net.opening_stage,"received")
        self.assertEqual(net.counts["packet"],1)

    def test_reader_exceptions_cannot_be_reported_as_an_absent_source(self):
        field = self.ctx.get_class.return_value.get
        field.side_effect = RuntimeError("not readable")
        with self.assertRaisesRegex(RuntimeError,"not readable"):
            local_mode(self.ctx,ROOM)
        with self.assertRaisesRegex(RuntimeError,"not readable"):
            self.source.poll(self.ctx)
        field.side_effect = None
        engine = field.return_value = Mock()
        engine.get.side_effect = OSError("mode")
        with self.assertRaises(OSError):
            local_mode(self.ctx,ROOM)
        engine.get.side_effect = None
        engine.get.return_value = None
        with self.assertRaisesRegex(ValueError,"game mode"):
            local_mode(self.ctx,ROOM)

    def test_missing_receive_queues_never_mean_listening(self):
        self.queues["app_queue"] = None
        self.assertEqual(self.source.poll(self.ctx), self.expected[:1])
        self.assertEqual(self.source.stage,"waiting_queues")
        self.queues["send_queue"] = None
        self.assertEqual(self.source.poll(self.ctx), [])
        self.assertEqual(self.source.stage,"waiting_queues")
        self.queues["app_queue"] = self.incoming
        self.assertEqual(self.source.poll(self.ctx), self.expected[1:])
        self.assertEqual(self.source.poll(self.ctx), [])
        self.assertEqual(self.source.stage,"listening")

    def test_a_previous_rooms_active_view_cannot_validate_a_later_result(self):
        from duelframe.live.events import ROOM
        from duelframe.live.series import Series
        s = Series.__new__(Series)
        s.mode,s.chosen,s.room_matched = ROOM,True,True
        s.room_visible = s.room_finished = False
        button = SimpleNamespace(group="DuelEndMessage",go_path="Panel/NextButton")
        ui = SimpleNamespace(top_view="DuelClient",content_stack=["RoomViewController","DuelClient"],
                             in_duel=True,duel_over=False,buttons=[button],dialog_stack=[])
        s.read = lambda:ui
        def check():
            s.next_poll = 0
            s.toss()
        with patch("duelframe.live.series.active",return_value=True):
            check()
            self.assertTrue(s.room_visible)
            ui.duel_over = True
            check()
            self.assertTrue(s.room_finished)
            ui.top_view,ui.in_duel,ui.duel_over = "PvpMenuMatchingViewController_Room",False,False
            check()
            self.assertFalse(s.room_visible or s.room_finished)
            ui.top_view,ui.in_duel,ui.duel_over = "DuelClient",True,True
            check()
            self.assertFalse(s.room_finished)

    def test_a_completed_room_without_opening_data_is_not_a_result(self):
        from duelframe.live.__main__ import play
        net = Events(None,SimpleNamespace(exists=lambda:False))
        player = SimpleNamespace(t=SimpleNamespace(over=None))
        series = SimpleNamespace(toss=Mock(),room_finished=True)
        net.child = Mock()
        net.child.stdin.flush.side_effect = lambda:net.pending.put(("drained",))
        with self.assertRaisesRegex(RoomEnded,"missed the room opening"):
            play(player,net,series)
        self.assertIsNone(player.t.over)
        net.child.stdin.write.assert_called_once_with(b"F")

    def test_packet_in_flight_before_result_confirmation_is_delivered(self):
        net = Events(None,SimpleNamespace(exists=lambda:False))
        net.child = Mock()
        net.pending.put(("reader","received",10,1))
        self.assertFalse(net.confirm_empty_result())
        self.assertFalse(net.confirm_empty_result())
        net.pending.put(("packet",b"opening",9))
        net.pending.put(("drained",))
        self.assertFalse(net.confirm_empty_result())
        self.assertTrue(net.drained)
        self.assertEqual(list(net.items),[("packet",b"opening",9)])
        net.child.stdin.write.assert_called_once_with(b"F")

    def test_result_confirmation_never_reopens_the_match_picker(self):
        from duelframe.live.__main__ import play
        net = Events(None,SimpleNamespace(exists=lambda:False))
        net.child = Mock()
        series = SimpleNamespace(toss=Mock(),room_finished=True)
        def delayed_ack():
            series.room_finished = False
            net.pending.put(("drained",))
        player = SimpleNamespace(t=SimpleNamespace(over=None),hand=SimpleNamespace(tend=delayed_ack))
        with self.assertRaisesRegex(RoomEnded,"missed the room opening"):
            play(player,net,series)
        series.toss.assert_called_once_with()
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
