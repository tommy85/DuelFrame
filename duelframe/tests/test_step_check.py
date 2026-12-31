"""Each submitted frame, SDK batch and Windows receipt has one place in the trace."""
import importlib.util
import struct
import unittest

from duelframe.live.activity import decision
from duelframe.live.packets import LIST, RESULT
from duelframe.room.step_check import check_receipt, compare


@unittest.skipUnless(importlib.util.find_spec("ladder_sdk"), "requires Agent Ladder SDK 1.9")
class Trace(unittest.TestCase):
    def test_artwork_receipt_is_scoped_to_the_posted_typed_declaration(self):
        actual,expected = [RESULT,[4041]],[RESULT,[3863]]
        ask = ["RunList",0,147,0]
        choice = dict(api="list",args=[1],card_id=3863)
        request = dict(frame=dict(window="RunList",subtype=147,choices=[choice]),facts=dict(ask=ask))
        receipt = dict(ask=ask,command=RESULT,frame=8,frames=[8],expected=expected,actual=actual,
                       observed=True,advanced=False,matched=True)
        entry = dict(seq=8,frames=[8],data=dict(seq=8,frames=[8],expected=expected,actual=actual,status="matched"))
        self.assertTrue(check_receipt(entry,receipt,{8:(request,0)}))
        for invalid in (dict(receipt,ask=["RunList",1,147,0]),dict(receipt,ask=["RunList",0,145,0])):
            with self.assertRaisesRegex(ValueError,"unconfirmed"):
                check_receipt(entry,invalid,{8:(request,0)})
        choice["card_id"] = 3801
        with self.assertRaisesRegex(ValueError,"unconfirmed"):
            check_receipt(entry,receipt,{8:(request,0)})

    def setUp(self):
        self.questions = []
        self.entries = []
        self.receipts = []
        for seq in (1, 2):
            frame = dict(window="RunDialog", subtype=4, choices=[dict(api="dialog", args=[0])])
            request = dict(duel="local", seq=seq, armed=True, frame=frame)
            question, answer = "0d0008000000", "00000000"
            steps = [dict(news=[question]), dict(response=answer), dict(row=0)]
            self.questions.append((request, steps))
            self.entries.append(dict(event="input", seq=seq, request=dict(request), options=[decision(request, 0, 0)]))
            self.entries.append(dict(event="output", seq=seq, index=0,
                                     sdk=dict(answers=1, batches=[dict(messages=[question], response=answer)])))
        for seq in (2, 1):
            matched = seq == 2
            self.receipts.append(dict(frame=seq, frames=[seq], observed=matched, advanced=not matched,
                                      command=RESULT if matched else None, matched=True if matched else None))
            data = dict(seq=seq, frames=[seq], actual=[RESULT, [0]] if matched else [], expected=[RESULT, [0]],
                        status="matched" if matched else "advanced")
            self.entries.append(dict(event="receipt", seq=seq, frames=[seq], data=data))
        self.end = dict(end=True, frames=2, sdk=2, outcome=[1, 1])
        self.entries.append(dict(event="complete", seq=2, pending=[],
                                 data=dict(frames=2, sdk=2, outcome=dict(result="Win", finish=1))))

    def compare(self):
        return compare(self.entries, iter(self.questions), iter(self.receipts), self.end, None)

    def test_confirmation_order_can_differ_from_request_order(self):
        self.assertEqual(self.compare(), dict(inputs=2, outputs=2, messages=2, answers=2, matched=1,
                                             advanced=1, payloads_checked=0))
        self.receipts[0].update(expected=[RESULT, [0]], actual=[RESULT, [0]])
        self.receipts[1].update(expected=[RESULT, [0]], actual=[])
        self.assertEqual(self.compare()["payloads_checked"], 1)

    def test_legacy_groups_flush_all_pending_frames_in_request_order(self):
        for r, entry in zip(self.receipts, self.entries[4:6]):
            del r["frames"], entry["data"]["frames"]
            r["frame"] = entry["seq"] = entry["data"]["seq"] = 2
        self.entries[4]["frames"], self.entries[5]["frames"] = [1, 2], []
        self.assertEqual(self.compare()["payloads_checked"], 0)
        for first, second in (([2], [1]), ([1], [2]), ([2, 1], [])):
            self.entries[4]["frames"], self.entries[5]["frames"] = first, second
            with self.assertRaisesRegex(ValueError, "legacy submission group"):
                self.compare()
        self.entries[4]["data"]["frames"] = [2, 1]
        with self.assertRaisesRegex(ValueError, "wrong submission group"):
            self.compare()

    def test_rematch_result_buttons_are_allowed_after_the_final_frame(self):
        for action in ("window paused", "window resumed", "button pressed"):
            self.entries.append(dict(event="control", action=action, seq=2, frames=[]))
        for step in ("确认本局结果", "确认结算页面"):
            self.entries.append(dict(event="control", action="对局操作", data=step, seq=2, frames=[]))
        self.assertEqual(self.compare()["result_controls"], 5)
        for extra in (self.entries[0], self.entries[3], self.entries[4], self.entries[6],
                      dict(event="control", action="engine issued", frames=[], seq=2),
                      dict(event="control", action="对局操作", data="开始下一局", frames=[], seq=2),
                      dict(event="control", action="对局操作", data="先攻", frames=[], seq=2),
                      dict(event="control", action="对局操作", data="后攻", frames=[], seq=2),
                      dict(event="control", action="button pressed", frames=[1], seq=2)):
            with self.subTest(kind=extra["event"]), self.assertRaisesRegex(ValueError, "after completion"):
                compare(self.entries + [extra], iter(self.questions), iter(self.receipts), self.end, None)

    def test_incomplete_inputs_outputs_and_receipts_are_rejected(self):
        for i in range(len(self.entries)):
            with self.subTest(missing=i), self.assertRaises(ValueError):
                compare(self.entries[:i] + self.entries[i+1:], iter(self.questions), iter(self.receipts), self.end, None)

    def test_unknown_legacy_command_must_be_a_verified_pass_or_empty_selection(self):
        for api, kind in (("pass", 39), ("multi", 137)):
            ask = ["RunList", 1, kind, 0]
            old = dict(frame=7, command=RESULT, ask=ask, matched=True, advanced=False, observed=True)
            data = dict(seq=7, expected=[None, None], actual=[RESULT, [0]], status="matched")
            entry = dict(seq=7, data=data, frames=[7])
            row = dict(api=api, args=[])
            request = dict(facts=dict(ask=ask), frame=dict(window="RunList", subtype=kind, choices=[row]))
            self.assertFalse(check_receipt(entry, old, {7: (request, 0)}))
            data["actual"] = [RESULT, [1]]
            with self.assertRaisesRegex(ValueError, "unconfirmed"):
                check_receipt(entry, old, {7: (request, 0)})
            data["actual"] = [LIST, dict(multi=True, res=[2])]
            with self.assertRaisesRegex(ValueError, "unconfirmed"):
                check_receipt(entry, dict(old, command=LIST), {7: (request, 0)})
            data["actual"] = [RESULT, [0]]
            row["args"] = [1]
            with self.assertRaisesRegex(ValueError, "invalid legacy"):
                check_receipt(entry, old, {7: (request, 0)})

    def test_changed_input_or_index_cannot_pass(self):
        self.entries[0]["request"]["duel"] = "different"
        with self.assertRaisesRegex(ValueError, "input mismatch"):
            self.compare()
        self.entries[0]["request"]["duel"] = "local"
        self.entries[1]["index"] = 1
        with self.assertRaisesRegex(ValueError, "choice mismatch"):
            self.compare()

    def test_changed_batch_response_or_menu_cannot_pass(self):
        self.entries[1]["sdk"]["batches"][0]["response"] = "01000000"
        with self.assertRaisesRegex(ValueError, "SDK exchange"):
            self.compare()
        self.entries[0]["options"][0]["value"] = 1
        with self.assertRaisesRegex(ValueError, "wrong option"):
            self.compare()

    def test_legacy_misses_have_to_match_the_diagnostic_log_exactly(self):
        notice = "7800100005748fc102"
        self.questions[0][1][0]["news"].insert(0, notice)
        sdk = self.entries[1]["sdk"]
        messages = sdk["batches"][0]["messages"]
        messages.insert(0, notice)
        self.compare()
        messages[0] = "7800100105748fc102"
        with self.assertRaisesRegex(ValueError, "SDK exchange"):
            self.compare()
        messages[0] = notice
        sdk["projection"] = 2
        with self.assertRaisesRegex(ValueError, "SDK exchange"):
            self.compare()
        messages.pop(0)
        self.compare()
        sdk["projection"] = 5
        with self.assertRaisesRegex(ValueError, "unsupported SDK exchange"):
            self.compare()

    def test_changed_submission_and_advanced_as_matched_are_rejected(self):
        self.entries[4]["frames"] = [1, 2]
        with self.assertRaisesRegex(ValueError, "submission group"):
            self.compare()
        self.entries[4]["frames"] = [2]
        self.entries[5]["data"]["status"] = "matched"
        with self.assertRaisesRegex(ValueError, "unconfirmed"):
            self.compare()

    def test_history_projection_preserves_the_recorded_contract_and_deck_positions(self):
        from duelframe.room.samples import seat_history
        if seat_history(3) is None:
            self.skipTest("streaming SDK required")
        group = "1f000002" + struct.pack("<I3BI3B",77,1,1,4,33,1,1,2).hex()
        ordered = "1f000002" + struct.pack("<I3BI3B",33,1,1,0,77,1,1,1).hex()
        top = "1e0101" + struct.pack("<I3B",99,1,1,6).hex()
        moved = "32" + struct.pack("<I8BI",0,1,1,6,8,1,2,1,10,0).hex()
        shuffle = "2001"
        old = [group,top]
        hand = [shuffle,moved,shuffle]
        for i, prefix in enumerate((old,hand)):
            self.questions[i][1][0]["news"][:0] = prefix
            sdk = self.entries[2*i+1]["sdk"]
            sdk["batches"][0]["messages"][:0] = prefix
            sdk["projection"] = 2
        self.compare()
        first, second = (self.entries[n]["sdk"] for n in (1,3))
        first["projection"] = second["projection"] = 3
        with self.assertRaisesRegex(ValueError, "SDK exchange mismatch"):
            self.compare()
        first["batches"][0]["messages"][0] = ordered
        self.assertEqual(self.compare()["messages"],7)
        second["batches"][0]["messages"].pop(0)
        with self.assertRaisesRegex(ValueError, "SDK exchange mismatch"):
            self.compare()
        self.questions[0][1][0]["news"].pop(1)
        first["batches"][0]["messages"].pop(1)
        self.assertEqual(self.compare()["messages"],5)
        second["projection"] = 2
        with self.assertRaisesRegex(ValueError,"projection changed"):
            self.compare()

    def test_a_new_trace_cannot_switch_formats_or_retain_hidden_deck_slots(self):
        from duelframe.room.samples import seat_history
        if seat_history(4) is None:
            self.skipTest("projection 4 required")
        for i in (1,3):
            self.entries[i]["sdk"]["projection"] = 4
        move = "32" + struct.pack("<I8BI",0,1,1,6,8,1,2,1,10,0).hex()
        self.questions[1][1][0]["news"].insert(0,move)
        batch = self.entries[3]["sdk"]["batches"][0]["messages"]
        batch.insert(0,move)
        with self.assertRaisesRegex(ValueError,"SDK exchange mismatch"):
            self.compare()
        batch[0] = "32" + struct.pack("<I8BI",0,1,1,0,8,1,2,1,10,0).hex()
        self.assertEqual(self.compare()["messages"],3)
        self.entries[3]["sdk"]["projection"] = 3
        with self.assertRaisesRegex(ValueError,"projection changed"):
            self.compare()

    def test_corrupt_receipt_fields_must_match_the_journal_even_when_they_agree(self):
        self.receipts[0].update(expected=[RESULT, [0]], actual=[RESULT, [0]])
        self.entries[4]["data"].update(expected=[RESULT, [1]], actual=[RESULT, [1]])
        with self.assertRaisesRegex(ValueError, "receipt payload"):
            self.compare()

    def test_mismatched_or_interrupted_terminal_cannot_pass(self):
        self.entries[-1]["data"]["outcome"]["result"] = "Lose"
        with self.assertRaisesRegex(ValueError, "final client"):
            self.compare()
        self.entries[-1]["event"] = "interrupted"
        with self.assertRaisesRegex(ValueError, "interrupted"):
            self.compare()
