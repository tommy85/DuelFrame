"""Only complete single-seat streams with confirmed actions can be labels."""
import importlib.util
import tempfile
import unittest

from duelframe.room import wire
from duelframe.room.record import Record
from duelframe.room.samples import export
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
        record(news=[start.hex(), *([missed] if change == "missed" else []), effect.hex()])
        if change != "answer":
            record(response="01000000")
        events = [dict(name=event)] if event else []
        events.append(dict(name="Outcome", result=result, finish=reason))
        record(request=dict(seq=2, armed=False, events=events))
        if change != "missing":
            record(news=([missed] if change == "missed" else []) + [end.hex()] * (2 if change == "twice" else 1))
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

    def test_result_is_relative_to_the_seat_and_labels_are_separate(self):
        for first, winner, result in ((0, 0, "Win"), (1, 1, "Win"), (1, 0, "Lose"), (0, 2, "Draw")):
            game, labels = export(self.sample(seat=first, winner=winner, result=result))
            self.assertEqual(game["goes_first"], first == 0)
            self.assertEqual(len(game["messages"]), 3)
            self.assertEqual(set(game), {"goes_first", "messages", "deck"})
            self.assertEqual(labels, [dict(message=1, response="01000000")])

    def test_unconfirmed_actions_and_damaged_or_mismatched_results_are_rejected(self):
        for event in ("ManualInput", "SubmitError", "Gap", "Stalled"):
            with self.subTest(event=event), self.assertRaises(ValueError):
                export(self.sample(event=event))
        for change in ("start", "end", "missing", "twice", "answer", "other"):
            with self.subTest(change=change), self.assertRaises(ValueError):
                export(self.sample(change=change))
        for kw in (dict(winner=1), dict(seat=2), dict(seat=1), dict(reason=1), dict(result="Draw")):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                export(self.sample(**kw))
