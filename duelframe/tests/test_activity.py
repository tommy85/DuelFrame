"""The desktop timeline has no authority over choices or hidden information."""

from copy import deepcopy
from types import SimpleNamespace
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from duelframe.live.activity import card_name, decision, failure_code, labels, public_event, stop_cause
from duelframe.live.session import Remote, Service
from duelframe.live.steps import Steps


class Activity(unittest.TestCase):
    def test_planned_steps_keep_their_own_receipt_even_after_later_requests(self):
        with tempfile.TemporaryDirectory() as folder:
            with Steps(Path(folder) / "duel.jsonl.gz", Mock()) as trace:
                service = SimpleNamespace(deck_key="own", own_deck=None)
                for n in (1, 2, 3):
                    q = dict(self.request(dict(api="phase", args=[3])), seq=n)
                    trace.before(q, service, None)
                    trace.after(0, 10, {})
                for n in (1, 2, 3):
                    trace("receipt", dict(seq=n, frames=[n], status="matched"))
                    self.assertEqual(trace.pending, list(range(n + 1, 4)))
            rows = list(map(json.loads, trace.path.read_text().splitlines()))
        self.assertEqual([(r["seq"], r["frames"]) for r in rows if r["event"] == "receipt"],
                         [(1, [1]), (2, [2]), (3, [3])])

    def test_each_request_is_flushed_before_the_answer_including_an_interruption(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "session.jsonl.gz"
            service = SimpleNamespace(deck_key="own", own_deck={"main": [1], "extra": []})
            with self.assertRaises(TimeoutError):
                with Steps(path, Mock()) as trace:
                    for n in (1, 2, 3):
                        q = dict(self.request(dict(api="pick", args=[0])), seq=n)
                        trace.before(q, service, None)
                        self.assertEqual(json.loads(trace.path.read_text().splitlines()[-1])["seq"], n)
                        if n == 3:
                            raise TimeoutError("timeout in private diagnostic path")
                        trace.after(0, 15, dict(answers=1, batches=[dict(messages=["10"], response="ff")]))
                        if n == 2:
                            trace("receipt", dict(seq=2, frames=[1, 2], status="matched"))
            rows = list(map(json.loads, trace.path.read_text().splitlines()))
        self.assertEqual([r["event"] for r in rows],
                         ["input", "output", "input", "output", "receipt", "input", "interrupted"])
        self.assertEqual(rows[4]["frames"], [1, 2])
        self.assertEqual(rows[-1]["pending"], [3])
        self.assertEqual(rows[0]["request"]["own_deck"], service.own_deck)
        self.assertNotIn("own_deck", rows[2]["request"])
        self.assertNotIn("private diagnostic", str(rows))

    def test_redacted_departure_codes(self):
        self.assertEqual(failure_code(TimeoutError("game did not capture mouse down")), "capture")
        self.assertEqual(failure_code(TimeoutError("no opening timing receipt or prompt")), "timing")
        self.assertEqual(failure_code(ValueError("incomplete room event at byte 31")), "event")
        self.assertEqual(failure_code(ValueError("private text")), "other")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "flag"
            for value in ("hotkey", "button", "close", "", "unrecognized"):
                path.write_bytes(value.encode())
                self.assertEqual(stop_cause(path), value if value in ("button", "hotkey", "close") else "stopped")

    def request(self, *choices, window="WaitInput", kind=5):
        board = dict(turn=0, turn_player=1, my_player=0, phase=2, lp=[8000, 8000])
        return dict(seq=1, duel="test", armed=True, events=[],
                    frame=dict(board=board, window=window, subtype=kind, choices=list(choices)))

    def test_pass_names_only_the_single_known_source(self):
        command = dict(api="command", args=[0, 13, 1, 3], card_id=41)
        q = self.request(dict(api="pass", args=[]), command)
        snapshot = deepcopy(q)
        info = dict(answers=1, wait_ms=45)
        with patch("duelframe.live.activity.labels", return_value={"41": "Shown"}):
            d = decision(q, 0, 52, info)
        self.assertEqual((d["card"], d["name"], d["answers"], d["row"]), (41, "Shown", 1, 1))
        self.assertEqual(q, snapshot)
        self.assertNotIn("choices", d)
        for other in (0, 42):
            q["frame"]["choices"] = [*snapshot["frame"]["choices"], dict(command, card_id=other)]
            self.assertNotIn("card", decision(q, 0, 52, info))
        q["frame"]["subtype"] = 8
        q["frame"]["choices"].pop()
        self.assertNotIn("card", decision(q, 0, 52, info))

    def test_hidden_rows_have_no_names_even_if_a_report_includes_them(self):
        db = Mock()
        for api in ("list", "blind", "pick", "multi"):
            q = self.request(dict(api=api, args=[2], card_id=500), window="RunList", kind=138)
            d = decision(q, 0, 123, dict(card=500, name="not shown"), db)
            self.assertFalse({"name", "card", "args", "slot"} & d.keys())
        db.name_in.assert_not_called()
        self.assertIsNone(public_event(["CardMove", 0, 0, 0, 500], 0))
        self.assertIsNone(public_event(["BattleAttack", 0, 0, -1, 0], 0))
        self.assertEqual(public_event(["ChainSet", 1, 4, 3, 0], 0),
                         dict(mine=False, action="ChainSet", link=3, card=0))

    def test_missing_or_mismatched_card_labels_do_not_change_input(self):
        db = Mock()
        db.name_in.side_effect = ValueError("missing table")
        with patch("duelframe.live.activity.labels", return_value={"0": "Hidden", "1": "甲\r\n乙", "3": ["Card"]}):
            self.assertEqual(card_name(db, 1, "en"), "")
            self.assertEqual(card_name(db, 2, "zh"), "")
            self.assertEqual(card_name(db, 1, "zh"), "甲乙")
            self.assertEqual(card_name(None, 0, "en"), "")
            self.assertEqual(card_name(None, 3, "en"), "")

    def test_english_names_allow_punctuation_and_use_the_local_translation_when_needed(self):
        db = Mock()
        with patch("duelframe.live.activity.labels", return_value={"1": "Agent ・A", "2": "名称"}):
            for invalid in (None, "   ", "\n", "中文", "あ", "カード", "한글", "𠀀"):
                db.name_in.return_value = invalid
                self.assertEqual(card_name(db, 1, "en"), "Agent ・A")
                self.assertEqual(card_name(db, 2, "en"), "")
            db.name_in.return_value = "First ・Name"
            self.assertEqual(card_name(db, 1, "en"), "First ・Name")
            db.name_in.return_value = "甲・乙"
            self.assertEqual(card_name(db, 1, "zh"), "甲・乙")

    def test_normalization_only_affects_label_validation(self):
        db = Mock()
        for lang, translated in (("zh", "甲・乙"), ("en", "Agent ・A")):
            with patch("duelframe.live.activity.labels", return_value={"1": translated}):
                for value in ("ｶｰﾄﾞ", "カード", "ひらがな", "한글", "\ufe0f", " \u0301 "):
                    with self.subTest(lang=lang, value=value):
                        db.name_in.return_value = value
                        self.assertEqual(card_name(db, 1, lang), translated)
                        self.assertEqual(card_name(db, 2, lang), "")
                db.name_in.return_value = "Ａ・Ｂ"
                self.assertEqual(card_name(db, 1, lang), "Ａ・Ｂ")

    def test_public_summon_uses_chinese_before_english_without_extra_information(self):
        hand = SimpleNamespace(reader=SimpleNamespace(db=None), say=Mock())
        remote = Remote(None, hand, None)
        shown = ["RunSpSummon", 1, 0, 0, 18825]
        table = {"zh": {"18825": "红龙"}, "en": {"18825": "Crimson Dragon"}}
        with patch.dict(os.environ, DUELFRAME_LANG="zh"), patch(
                "duelframe.live.activity.labels", side_effect=table.get) as lookup:
            remote.public(shown, 0)
            hand.say.assert_called_with("public", dict(action="RunSpSummon", mine=False, link=0,
                                                      card=18825, name="红龙"))
            lookup.assert_called_once_with("zh")
            for missing in (None, "", "  ", "ドラゴン", []):
                table["zh"]["18825"] = missing
                remote.public(shown, 0)
                self.assertEqual(hand.say.call_args.args[1]["name"], "Crimson Dragon")
                row = dict(api="command", args=[0, 14, 0, 2], card_id=18825)
                self.assertEqual(decision(self.request(row), 0, 1)["name"], "Crimson Dragon")
            lookup.reset_mock()
            remote.public(["RunSpSummon", 1, 0, 0, 0], 0)
            self.assertNotIn("name", hand.say.call_args.args[1])
            lookup.assert_not_called()

    def test_display_names_follow_current_mapping_and_artwork(self):
        self.addCleanup(labels.cache_clear)
        labels.cache_clear()
        data = {"schema": "duelframe.display-names/1", "names": {"10": "甲", "11": "ドラゴン", "20": "乙", "21": "丙"}}
        cards = SimpleNamespace(md={100: 10, 101: 11, 102: 20, 103: 21}, art={11: 10, 21: 20})
        with patch.object(Path, "read_text", return_value=json.dumps(data)), patch(
                "duelframe.cards.name_catalogue", return_value=cards):
            self.assertEqual(card_name(None, 101, "zh"), "甲")
            self.assertEqual(card_name(None, 103, "zh"), "丙")
            self.assertEqual(card_name(None, 100, "zh"), "甲")
            labels.cache_clear()
            cards.md[100] = 20
            self.assertEqual(card_name(None, 100, "zh"), "乙")
            self.assertEqual(card_name(None, 10, "zh"), "")
            self.assertEqual(card_name(None, True, "zh"), "")

    def test_local_english_fallback_never_replaces_a_packaged_chinese_title(self):
        db = Mock()
        db.name_in.side_effect = lambda lang, mid: "Local name" if lang == "en" else ""
        with patch("duelframe.live.activity.labels", return_value={"1": "甲"}):
            self.assertEqual(card_name(db, 1, "zh"), "甲")
            self.assertEqual(card_name(db, 2, "zh"), "Local name")
            self.assertEqual(card_name(db, 1, "en"), "Local name")
        self.addCleanup(labels.cache_clear)
        for obj in ({"2": "旧表"}, {"schema": "unsupported", "2": "错误"}, []):
            labels.cache_clear()
            with patch.object(Path,"read_text",return_value=json.dumps(obj)):
                self.assertEqual(card_name(None, 2, "zh"), "旧表" if obj and "schema" not in obj else "")

    def test_reporting_is_optional_and_not_in_the_sdk_frame(self):
        q = self.request(dict(api="phase", args=[5]))
        service = Service("http://127.0.0.1:19441")
        lines = []
        hand = SimpleNamespace(say=lambda event, item: lines.append((event, item)))
        def hold(ready, seconds):
            import time
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                if (reply := ready()) is not None:
                    return reply
                time.sleep(.001)
        hand.hold = hold
        journal = Mock()
        remote = Remote(service, hand, journal)
        with patch("duelframe.live.session.HTTPConnection") as transport:
            link = transport.return_value
            response = link.getresponse.return_value
            response.status = 200
            for seq, n, expected in ((1, 2, 2), (2, 0, 2), (3, None, None)):
                q["seq"] = seq
                info = {} if n is None else dict(activity=dict(answers=n, wait_ms=6))
                response.read.return_value = json.dumps(dict(duel="test", seq=seq, index=0, **info))
                self.assertEqual(remote(q), 0)
                self.assertEqual(json.loads(link.request.call_args.args[2]), q)
                self.assertEqual(link.request.call_args.args[3]["X-DuelFrame-Activity"], "1")
                self.assertEqual(remote.sdk_answers, expected)
                self.assertEqual(lines[-1][0], "decision")
                self.assertEqual(lines[-1][1].get("answers"), n)
            self.assertEqual(remote.questions, 3)
            self.assertEqual(journal.call_count, 3)
            self.assertEqual([event for event, _ in lines], ["board", "prompt", "decision",
                                                             "prompt", "decision", "prompt", "decision"])
