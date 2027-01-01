"""Only complete single-seat streams with confirmed actions can be labels."""
import importlib.util
import tempfile
import unittest
from unittest.mock import patch

from duelframe.room import wire
from duelframe.room.record import Record
from duelframe.room.samples import export, public_packets, seat_history
from duelframe.room.server import Duel, trace_batch


@unittest.skipUnless(importlib.util.find_spec("ladder_sdk"), "requires Agent Ladder SDK 1.9")
class Training(unittest.TestCase):
    def sample(self, *, seat=0, winner=0, result="Win", reason=4, change=None, event=None, strict=False):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        record = Record(folder.name, 1, "training", require_closing=strict)
        record(deck=dict(main=[1] * 40, extra=[]))
        start = wire.say(wire.START, "2B2i4H", seat, 5, 8000, 8000, 40, 0, 40, 0)
        end = wire.say(wire.WIN, "2B", winner, 0)
        effect = wire.say(wire.SELECT_YESNO, "BI", 1-seat if change == "other" else seat, 2003)
        if change == "start":
            start = start[:-1]
        if change == "end":
            end = end[:1]
        record(request=dict(seq=1, armed=True, events=[]))
        missed = "7800100005748fc102"
        record(news=[start.hex(), *([missed] if change == "missed" else []), effect.hex(),
                     *(["2000"] if change == "pending" else [])])
        if change == "separate":
            record(news=["2000"])
        if change != "answer":
            record(response="01000000")
        events = [dict(name=event)] if event else []
        events.append(dict(name="Outcome", result=result, finish=reason))
        record(request=dict(seq=2, armed=False, events=events))
        if change != "missing":
            record(news=([missed] if change == "missed" else []) + [end.hex()] * (2 if change == "twice" else 1))
        if change == "trailing":
            record(news=["2000"])
        record(over=result)
        return record.path

    def test_missed_notifications_are_diagnostic_only_even_at_the_end(self):
        self.assertEqual(export(self.sample(change="missed")), export(self.sample()))
        sent, records = [], []
        d = Duel("notices", 1, None, print, lambda **data: records.append(data))
        missed = bytes.fromhex("7800100005748fc102")
        events = [bytes.fromhex(s) for s in ("4b01", "4c02", "4901", "4a", "020800a3a95705")]
        messages = [missed, *events, missed]
        d.send(messages)
        d.enter(lambda op, data: sent.append(data), lambda: None)
        self.assertEqual(sent, events)
        self.assertEqual(records[0]["news"], [m.hex() for m in messages])
        activity = dict(batches=[])
        trace_batch(activity, messages)
        self.assertEqual(activity["batches"][0]["messages"], [m.hex() for m in events])

    def test_blind_group_training_labels_and_diagnostics_share_one_stream(self):
        history = seat_history()
        if history is None:
            self.skipTest("streaming SDK required")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        record = Record(folder.name, 1, "test")
        record(deck=dict(main=[1]*40,extra=[]))
        record(request=dict(seq=1,armed=True,events=[]))
        start = wire.say(wire.START,"2B2i4H",0,5,8000,8000,40,0,40,0)
        group = wire.say(wire.CONFIRM_CARDS,"3BI3BI3B",0,0,2,9,1,1,7,5,1,1,8)
        shown = wire.say(wire.CONFIRM_CARDS,"3BI3BI3B",0,0,2,5,1,1,0,9,1,1,1)
        move = wire.say(wire.MOVE,"I8BI",0,1,1,5,8,1,2,3,10,0)
        shuffle = wire.say(wire.SHUFFLE_DECK,"B",1)
        ask = wire.say(wire.SELECT_YESNO,"BI",0,101)
        end = wire.say(wire.WIN,"BB",0,0)
        answer = bytes(4)
        messages = [start,group,shuffle,move,shuffle,ask]
        record(news=[m.hex() for m in messages])
        record(response=answer.hex())
        record(request=dict(seq=2,armed=False,events=[dict(name="Outcome",result="Win",finish=4)]))
        record(news=[end.hex()])
        record(over="Win")
        game,labels = export(record.path)
        activity = dict(batches=[])
        trace_batch(activity,messages,answer,history=history)
        trace_batch(activity,[end],history=history)
        source = wire.say(wire.MOVE,"I8BI",0,1,1,0,8,1,2,3,10,0) if getattr(history,"projection",3) >= 4 else move
        expected = [m.hex() for m in (start,shown,source,shuffle,ask,end)]
        self.assertEqual(game["messages"],expected)
        self.assertEqual(labels,[dict(message=4,response=answer.hex())])
        self.assertEqual([m for batch in activity["batches"] for m in batch["messages"]],expected)

    def test_legacy_target_flag_and_projected_training_response(self):
        ask = bytes.fromhex("0f010201010200000000000402040000000000040604")
        committed = ask[:2]+b"\0"+ask[3:]
        self.assertEqual(public_packets([ask],legacy=True),[ask.hex()])
        for flag,reply in ((0,"0101"), (1,"ffffffff"), (2,"0100"), (2,"ffffffff"),
                           (0,"ffffffff00000000")):
            target = ask[:2]+bytes([flag])+ask[3:]
            folder = tempfile.TemporaryDirectory()
            self.addCleanup(folder.cleanup)
            record = Record(folder.name,1,"test")
            record(deck=dict(main=[1]*40,extra=[]))
            record(request=dict(seq=1,armed=True,events=[]))
            start = wire.say(wire.START,"2B2i4H",1,5,8000,8000,40,0,40,0)
            record(news=[start.hex(),target.hex()])
            record(response=reply)
            record(request=dict(seq=2,armed=False,events=[dict(name="Outcome",result="Win",finish=4)]))
            record(news=[wire.say(wire.WIN,"BB",1,0).hex()])
            record(over="Win")
            expected, = public_packets([target])
            if expected == committed.hex() and reply.startswith("ffffffff"):
                with self.assertRaisesRegex(ValueError,"legal label"):
                    export(record.path)
            else:
                game,labels = export(record.path)
                self.assertEqual(game["messages"][1],expected)
                self.assertEqual(labels,[dict(message=1,response=reply)])

    def test_result_is_relative_to_the_seat_and_labels_are_separate(self):
        for first, winner, result in ((0, 0, "Win"), (1, 1, "Win"), (1, 0, "Lose"), (0, 2, "Draw")):
            game, labels = export(self.sample(seat=first, winner=winner, result=result))
            self.assertEqual(game["goes_first"], first == 0)
            self.assertEqual(len(game["messages"]), 3)
            self.assertEqual(set(game), {"goes_first", "messages", "deck"})
            self.assertEqual(labels, [dict(message=1, response="01000000")])

    def test_participant_contract_controls_what_can_be_logged(self):
        d = Duel("stream",1,None,print)
        shown = wire.say(wire.CONFIRM_CARDS,"3BI3BI3B",0,0,2,9,1,1,7,5,1,1,8)
        ask = wire.say(wire.SELECT_YESNO,"BI",0,101)
        packets = [shown,wire.say(wire.RANDOM_SELECTED,"6B",0,1,1,1,7,8),ask]
        d.observer("1.9",None)
        report = dict(batches=[])
        d.trace(report,packets)
        self.assertEqual(report["projection"],2)
        self.assertEqual(report["batches"][0]["messages"],[shown.hex(),ask.hex()])
        for version,header in ((None,None),("1.9.1",None),("1.9","3"),("1.9.1","5"),("1.9.2","4")):
            report = dict(batches=[])
            d.observer(version,header)
            d.trace(report,packets)
            self.assertEqual(report,{})
        with patch("duelframe.room.server.seat_history",return_value=None):
            d.observer("1.9.1","3")
            report = dict(batches=[])
            d.trace(report,packets)
            self.assertEqual(report,{})
        if seat_history(3) is not None:
            d.observer("1.9.1","3")
            report = dict(batches=[])
            d.trace(report,packets)
            self.assertEqual(report["projection"],3)
            self.assertEqual(report["batches"][0]["messages"],
                             [wire.say(wire.CONFIRM_CARDS,"3BI3BI3B",0,0,2,5,1,1,0,9,1,1,1).hex(),ask.hex()])

    def test_unmarked_intermediate_history_cannot_claim_the_preview_contract(self):
        class Intermediate:
            def feed(self,msg,body):
                return [] if msg==wire.HINT else [(msg,body[:3]+bytes(8))]

            def finish(self):
                return []

        with patch("ladder_sdk.SeatHistory",Intermediate,create=True):
            self.assertIsNone(seat_history(3))
            self.assertIsNone(seat_history(4))

    def test_trace_uses_the_participants_contract_for_hints_timing_and_source_slots(self):
        d = Duel("stream",1,None,print)
        hint = wire.say(wire.HINT,"BBI",2,0,73)
        move = wire.say(wire.MOVE,"I8BI",0,1,1,37,8,1,2,5,10,911)
        ask = wire.say(wire.SELECT_CHAIN,"3BII",0,0,0,3,77)
        raw = [hint,move,ask]
        idle = bytes([wire.SELECT_IDLECMD])+bytes(8)+bytes([1,1])
        self.assertEqual(public_packets([idle],legacy=True),[idle.hex()])
        earlier = [hint.hex(),(move[:-4]+bytes(4)).hex(),ask.hex()]
        current = [wire.say(wire.MOVE,"I8BI",0,1,1,0,8,1,2,5,10,0).hex(),
                   (ask[:-8]+bytes(8)).hex()]
        for sdk,revision,expected in (("1.9",2,earlier),("1.9.1",3,earlier),("1.9.1",4,current),("1.9.2",5,current)):
            d.observer(sdk,None if revision==2 else str(revision))
            report = dict(batches=[])
            d.trace(report,raw)
            if revision>2 and seat_history(revision) is None:
                self.assertEqual(report,{})
            else:
                self.assertEqual(report["projection"],revision)
                self.assertEqual(report["batches"][0]["messages"],expected)

    def test_only_projection_five_orders_a_hand_display_and_normalizes_chain_priority(self):
        duel = Duel("stream",1,None,print)
        later = wire.say(31,"3BI3BI3B",1,0,2,99,0,2,4,88,0,2,2)
        ordered = wire.say(31,"3BI3BI3B",1,0,2,88,0,2,2,99,0,2,4)
        chain = wire.say(wire.SELECT_CHAIN,"3BII2BI4BI",1,1,0,0,0,0,0,77,1,16,3,5,77*16)
        normalized = chain[:3]+bytes([1])+chain[4:]
        for version,revision,expected in (("1.9.1",4,[later,chain]),("1.9.2",5,[ordered,normalized])):
            duel.observer(version,str(revision))
            report = dict(batches=[])
            duel.trace(report,[later,chain])
            if seat_history(revision) is None:
                self.assertEqual(report,{})
            else:
                self.assertEqual(report["projection"],revision)
                self.assertEqual(report["batches"][0]["messages"],[m.hex() for m in expected])

    def test_unconfirmed_actions_and_damaged_or_mismatched_results_are_rejected(self):
        for event in ("ManualInput", "SubmitError", "Gap", "Stalled"):
            with self.subTest(event=event), self.assertRaises(ValueError):
                export(self.sample(event=event))
        for change in ("start", "end", "missing", "twice", "answer", "other", "pending", "separate", "trailing"):
            with self.subTest(change=change), self.assertRaises(ValueError):
                export(self.sample(change=change))
        for kw in (dict(winner=1), dict(seat=2), dict(seat=1), dict(reason=1), dict(result="Draw")):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                export(self.sample(**kw))
