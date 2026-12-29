"""The desktop client and the optional private shadow, with fake Windows transports."""

from collections import Counter, deque
import gzip
import json
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from duelframe.cards import Cards
from duelframe.live.decks import artwork, encode, export
from duelframe.live.events import RANKED, ROOM, SOLO, RoomEnded, Snapshot, entries, local_mode
from duelframe.live.link import Link
from duelframe.live.clicks import CheckedInput, Clicks, bind_list
from duelframe.live.direct import Direct
from duelframe.live.solo import SoloShadow, exchange
from duelframe.live.player import Frames, Player, fits, sends
from duelframe.live.steps import Steps
from duelframe.live.packets import CLOCK, COMMAND, RESULT, PHASE, INPUT, EFFECT, chain
from duelframe.live.table import Table
from duelframe.live.roomstate import Room, STEP
from duelframe.live.session import Service, compare_recipe, load_deck, opening_artwork, selected_recipe
from duelframe.room.server import Host
from duelframe.room.verify import Observations, verify
from duelframe.shadow.client import OutOfSync, Process
from duelframe.shadow.mend import Mend
from duelframe.shadow.placement import public_step
from duelframe.shadow.base import MONSTER
from duelframe.shadow.audit import audit_seat
from duelframe.shadow import engine


CARDS = Cards.load()


class Verification(unittest.TestCase):
    def test_desktop_requires_only_sdk_19(self):
        from duelframe.live.diagnose import server

        with patch("duelframe.live.diagnose.HTTPConnection") as connection:
            reply = connection.return_value.getresponse.return_value
            reply.status = 200
            for versions in (dict(sdk="1.9"), dict(sdks=["1.9"]), dict(sdk="1.9", sdks=["1.9"])):
                reply.read.return_value = json.dumps(dict(service="duelframe.room", ready=True, **versions))
                server("http://127.0.0.1:19441")
            for versions in (dict(sdk="1.7"), dict(sdk="1.8"), dict(sdks=["1.8", "1.9"]),
                             dict(sdk="1.8", sdks=["1.9"]), dict(sdks="1.9"), dict(sdks=["1.99"])):
                reply.read.return_value = json.dumps(dict(service="duelframe.room", ready=True, **versions))
                with self.assertRaisesRegex(ValueError, "服务版本"):
                    server("http://127.0.0.1:19441")

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "record.gz"
        self.cards = Cards([(1, 17, 1, 2, 4, 10, 20)], md=[(10, 1)])
        row = dict(api="dialog", args=[0])
        deck = encode([10], [])
        self.client = [
            dict(decks=[deck, None], first=True, room=True, receipts=True),
            dict(posted=1, row=0, choice=row),
            dict(receipt=dict(observed=False, advanced=True, matched=None)),
            dict(seat=0, duel="game", seq=2, armed=True, prediction=dict(seq=2), frame=dict(choices=[row]),
                 facts=dict(log_at=0, log=[[]], ask=["RunDialog", 4, 1, 3])),
            dict(
                end=True,
                frames=2,
                decisions=1,
                packets=2,
                changed=0,
                unforeseen=0,
                client={"answered unseen": 1},
                outcome=[1, 1],
                shadow=dict(stats={}, questions=1, rows=1),
            ),
        ]
        q = dict(duel="game", deck_key=self.cards.md_key(deck))
        self.server = [
            dict(deck=dict(main=[1], extra=[])),
            dict(request=dict(q, seq=1, armed=True, frame=dict(choices=[row]), events=[],
                              facts=dict(log_at=0, log=[[]], ask=["RunDialog", 4, 1, 3]))),
            dict(row=0),
            dict(request=dict(q, seq=2, armed=False, events=[dict(name="Outcome", result="Win", finish=1)])),
            dict(over="Win"),
        ]

    def check(self):
        with gzip.open(self.path, "wt") as out:
            for record in self.client:
                print(json.dumps(record), file=out)
        with (
            patch("duelframe.room.verify.check", return_value=(dict(requests=2, questions=1), [])),
            patch("duelframe.room.verify.lines", return_value=iter(self.server)),
        ):
            return verify(self.path, "server", cards=self.cards)

    def test_advancement_is_not_a_local_receipt(self):
        counts = self.check()
        self.assertEqual((counts["observed"], counts["advanced"], counts["decisions"]), (0, 1, 1))
        self.assertEqual(counts["matched_questions"], 1)

    def test_unselected_options_and_predictions_must_match_too(self):
        self.client[3]["frame"]["choices"].append(dict(api="dialog", args=[1]))
        with self.assertRaisesRegex(ValueError, "matching shadow"):
            self.check()
        self.client[3]["frame"]["choices"].pop()
        self.client[3]["prediction"].update(needs=["forced"], ahead=dict(forced=True))
        with self.assertRaisesRegex(ValueError, "wrong facts"):
            self.check()
        self.server[1]["request"]["facts"]["forced"] = True
        self.assertEqual(self.check()["matched_predictions"], 1)

    def test_receipts_and_sdk_closure_are_required(self):
        removed = self.client.pop(2)
        with self.assertRaisesRegex(ValueError, "receipt count"):
            self.check()
        self.client.insert(2, removed)
        self.server.pop()
        with self.assertRaisesRegex(ValueError, "missing result"):
            self.check()

    def test_terminal_board_and_result_must_match_both_logs(self):
        board = dict(my_player=0, lp=[4000, 0], turn=1)
        end = dict(board=board, log_at=1, log=[["DuelEnd", 1, 1, 0, 0]], throws=[], result=1, finish=1)
        self.client[0]["through_end"] = True
        self.client[-1]["shadow"].update(through_end=True, rows=2)
        self.client.insert(-1, dict(terminal=end))
        self.server[-2]["request"].update(frame=dict(board=board))
        counts = self.check()
        self.assertTrue(counts["through_end"])
        self.assertEqual(counts["terminal_rows"], 1)
        end["board"] = dict(board, lp=[0, 4000])
        with self.assertRaisesRegex(ValueError, "terminal board"):
            self.check()
        self.client.pop(-2)
        with self.assertRaisesRegex(ValueError, "missing terminal"):
            self.check()

    def test_early_zone_has_the_same_menu_across_the_activation(self):
        facts = self.client[3]["facts"]
        facts.update(ask=["WaitInput", 7, 5, -1], log=[["CardHappen", 0, 9, 0, 9]], said=None, happened=[dict(card=9)])
        self.server[1]["request"]["facts"].update(ask=facts["ask"], log=[], said={"text": 1}, happened=[])
        self.assertEqual(self.check()["early_placements"], 1)
        facts["log"][0][0] = "HandShuffle"
        with self.assertRaisesRegex(ValueError, "matching shadow"):
            self.check()

    def test_the_hud_chose_a_zone_before_an_intervening_cost(self):
        source = dict(api="command", card_id=30, args=[0, 13, 1, 2])
        before = dict(seq=7, frame=dict(board={"old": True}, choices=[source]), facts=dict(ask=["WaitInput", 2]))
        zone = dict(board=before["frame"]["board"], choices=[dict(api="target", args=[0, 2, 0, 12])])
        query = dict(seq=8, frame=zone, events=[dict(name="Submitted", request=7, choice=0)],
                     facts=dict(log=[], log_at=0, ask=["WaitInput", 7, 12, -1], placing=dict(card=30, at=[0, 13, 1])))
        receipt = dict(frame=dict(zone, board={"old": False}), row=0,
                       facts=dict(ask=query["facts"]["ask"], log=[["CardMove", 0, 26, 30, 41]],
                                  placing=dict(card=30, at=[0, 13, 0])))
        cost = dict(frame=dict(choices=[]), facts=dict(log=[], ask=["RunList", 0, 40, 0]))
        o = Observations()
        o.previous = before, 0
        o.observe(cost)
        o.observe(receipt)
        with self.assertRaisesRegex(ValueError, "placement menu"):
            o.compare(query, 1)
        o.previous = before, 0
        o.compare(query, 0)
        self.assertEqual((o.early, o.matched, list(o.questions)), (1, 1, [(0, cost)]))

    def test_reject_another_deck_and_unrelated_duel(self):
        self.server[1]["request"]["duel"] = "other"
        with self.assertRaisesRegex(ValueError, "session"):
            self.check()
        self.client[0]["decks"][1] = encode([10], [])
        with self.assertRaisesRegex(ValueError, "only our own"):
            self.check()

    def test_reject_gaps_and_wrong_actions(self):
        self.server[2]["row"] = -1
        with self.assertRaisesRegex(ValueError, "invalid action"):
            self.check()
        self.client[3]["facts"]["log_at"] = 1
        with self.assertRaisesRegex(ValueError, "log row"):
            self.check()


class HandSummon(unittest.TestCase):
    @staticmethod
    def step(ask, choices, occupied=True):
        field = dict(player=0, locate=4, index=0, card_id=11)
        hand = dict(player=0, locate=13, index=0, card_id=17)
        counts = [[0] * 18, [0] * 18]
        counts[0][4], counts[0][13] = int(occupied), 1
        board = dict(my_player=0, turn=0, turn_player=0, phase=2, lp=[8000, 8000],
                     cards=[field, hand] if occupied else [hand], counts=counts)
        facts = dict(ask=["WaitInput", *ask], log_at=0, log=[])
        if ask[0] == 7:
            facts.update(placing=dict(card=17))
        return dict(duel="room", events=[], armed=True, frame=dict(choices=choices, board=board),
                    facts=facts, gy_command=2, ed_command=2, attack_targets=1)

    def setUp(self):
        action = dict(api="command", args=[0, 13, 0, 2], card_id=17)
        self.source = self.step([2, 0, 2], [action])
        zones = [dict(api="target", args=[0, z, 0, 12], card_id=0) for z in range(5)]
        self.cost = self.step([8, 17, 2], [dict(zones[4], card_id=11), dict(api="pass", args=[])])
        self.zone = self.step([7, 90, -1], zones, False)
        self.follower = Mock()
        self.follower.summon.side_effect = [self.cost, self.zone]
        self.seat = SimpleNamespace(events=[dict(name="Submitted", choice=0, request=1)])
        self.sdk = Mock(side_effect=[0, 4])
        self.player = Player(SimpleNamespace(me=0, seat=self.seat), self.follower, Frames(self.sdk), Mock(), Mock())
        self.player.frames.seq = 1
        self.player.begun = True
        self.player.owed = [("answer", self.source, dict(row=0))]

    def test_the_cost_precedes_the_zone_and_each_is_posted_once(self):
        row = self.player.place(42, 31)
        self.assertEqual(row["args"][1], 4)
        self.assertEqual([call.args[0]["facts"]["ask"] for call in self.sdk.call_args_list],
                         [["WaitInput", 8, 17, 2], ["WaitInput", 7, 42, -1]])
        self.assertEqual(self.sdk.call_args_list[1].args[0]["events"], [dict(name="Submitted", request=2, choice=0)])
        self.follower.question.assert_not_called()
        self.player.take("tell", dict(armed=False, facts=None))
        self.assertEqual(self.player.ask(self.cost, True), self.cost["frame"]["choices"][0])
        self.assertEqual(self.player.ask(self.zone, True), row)
        self.assertFalse(self.player.planned)
        self.assertEqual(self.follower.question.call_count, 2)
        self.assertEqual(self.sdk.call_count, 2)

    def test_position_result_does_not_confirm_the_preselected_zone(self):
        self.zone["frame"].update(window="WaitInput", subtype=7)
        self.zone["facts"]["ask"][2] = 42
        chosen = self.zone["frame"]["choices"][4]
        position = self.step([10, 0, 42], [dict(api="dialog", args=[1])])
        position["facts"]["ask"][0] = "RunDialog"
        position["frame"].update(window="RunDialog", subtype=10)
        for planned in (False, True):
            with self.subTest(planned=planned), tempfile.TemporaryDirectory() as folder, \
                    Steps(Path(folder) / "game.jsonl.gz", Mock()) as trace:
                service = SimpleNamespace(deck_key="own", own_deck=None)
                seat = SimpleNamespace(placed=(42, chosen), scales=False, events=[], zones=31,
                                       earlier=Mock(side_effect=[("WaitInput", 7, 42, -1), None]),
                                       request=Mock(side_effect=[self.zone, position]))

                def answer(request):
                    trace.before(request, service, None)
                    index = 4 if request["frame"]["subtype"] == 7 else 0
                    trace.after(index, 0, {})
                    return index

                player = Player(SimpleNamespace(me=0, seat=seat, room=None), Mock(), Frames(answer), Mock(), trace)
                player.early = True
                player.hand.do.side_effect = lambda ask, rows, plan, want: want
                player.frames.post(self.zone)
                if planned:
                    player.planned.append((self.zone, 4, 1))
                else:
                    player.zone_frame = 1
                player.question("RunDialog", 10, 0, 42)
                self.assertEqual(trace.pending, [1])
                self.assertEqual(player.zone_frame, 1)
                player.question("WaitInput", 7, 42, -1)
                self.assertEqual(trace.pending, [])
                self.assertIsNone(player.zone_frame)
                records = map(json.loads, trace.path.read_text().splitlines())
                self.assertEqual([(r["frames"], r["data"]["actual"][0]) for r in records if r["event"] == "receipt"],
                                 [([2], RESULT), ([1], COMMAND)])

    def test_a_hand_summon_can_require_two_public_tributes_on_the_other_field(self):
        board = self.source["frame"]["board"]
        board["counts"][1][1] = board["counts"][1][4] = 1
        board["cards"].extend(dict(player=1, locate=z, index=0, card_id=31+z, face_up=True) for z in (1, 4))
        confirm = self.step([3, 1, 0], [dict(api="dialog", args=[1]), dict(api="dialog", args=[0])])
        confirm["facts"]["ask"][0] = "RunDialog"
        payments = [dict(api="target", args=[1, z, 0, 12], card_id=31+z) for z in (1, 4)]
        one = self.step([8, 17, 2], payments)
        two = self.step([8, 17, 2], payments[1:])
        self.zone["frame"]["choices"] = [dict(api="target", args=[1, z, 0, 12], card_id=0) for z in range(5)]
        for q in (confirm, one, two, self.zone):
            q["frame"]["board"] = board
        self.follower.summon.side_effect = [confirm, one, two, self.zone]
        self.sdk.side_effect = [0, 0, 0, 3]
        self.assertEqual(self.player.place(42, 31 << 16)["args"], [1, 3, 0, 12])
        for question in (confirm, one, two, self.zone):
            self.player.ask(question, True)
        self.assertFalse(self.player.planned)
        self.assertEqual(self.sdk.call_count, 4)

    def test_a_changed_payment_is_neither_clicked_nor_reissued(self):
        self.player.place(42, 31)
        changed = dict(self.cost, frame=dict(self.cost["frame"], choices=self.cost["frame"]["choices"][::-1]))
        with self.assertRaisesRegex(OutOfSync, "frame changed"):
            self.player.ask(changed, True)
        with self.assertRaisesRegex(OutOfSync, "never confirmed"):
            self.player.end("Win", 1)
        self.assertEqual(self.sdk.call_count, 2)
        self.player.hand.do.assert_not_called()

    def test_no_unobserved_card_or_opponent_change_can_enter_the_plan(self):
        self.assertTrue(public_step(self.source, self.cost, 0))
        self.cost["frame"]["board"]["cards"][0]["card_id"] = 99
        self.assertFalse(public_step(self.source, self.cost, 0))
        self.zone["frame"]["board"]["counts"][1][13] += 1
        self.assertFalse(public_step(self.source, self.zone, 0))
        self.zone["frame"]["board"]["counts"][1][13] -= 1
        self.zone["facts"]["extra"] = [12]
        self.assertFalse(public_step(self.source, self.zone, 0))

    def test_no_cost_preview_when_all_offered_zones_are_empty(self):
        self.assertIsNone(self.player.plan_placement(42, 15))
        self.follower.summon.assert_not_called()
        self.sdk.assert_not_called()

    def test_one_repeated_cost_cannot_prompt_the_agent_again(self):
        self.follower.summon.side_effect = [self.cost, self.cost]
        with self.assertRaisesRegex(OutOfSync, "did not advance"):
            self.player.place(42, 31)
        self.assertEqual(self.sdk.call_count, 1)


class Decks(unittest.TestCase):
    def setUp(self):
        self.cards = Cards(
            [(i, 17, 1, 2, 4, 10, 20) for i in (1, 2, 3)], [(4, 1)], [(10, 1), (20, 2), (30, 3), (40, 4), (50, 1)]
        )

    def test_ydk_roundtrip_and_missing_copies(self):
        deck, missing = artwork(encode([10, 10, 10, 20], [30]), {10: 1, 40: 1, 50: 1, 30: 1}, self.cards)
        self.assertEqual(deck["m"]["ids"], [40, 10, 50, 20])
        self.assertEqual(missing, {2: 1})
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "牌表.ydk"
            p.write_text("#name:X\n" + export(deck, self.cards) + "999999999\n", "utf-8-sig")
            with patch.object(Cards, "load", return_value=self.cards):
                self.assertEqual(self.cards.md_key(load_deck(p)), self.cards.md_key(deck))
                p.write_text("#main\n99oops\n2", "utf8")
                with self.assertRaises(ValueError):
                    load_deck(p)

    def test_preflight_identifies_only_the_selected_mode_and_own_deck(self):
        cached = {300: ([40, 20], [10]), 501: ([30, 20], [10])}
        data = {"Deck": {"maindeck_id": 300}, "Room": {"deck_info": {"deck_id": "501"}}}
        self.assertEqual(selected_recipe(data, cached, "room"), encode([30, 20], [10]))
        deck = encode([20, 10], [50])
        self.assertTrue(compare_recipe(deck, selected_recipe(data, cached, "ranked"), self.cards))
        with self.assertRaisesRegex(OutOfSync, "内容不一致"):
            compare_recipe(deck, selected_recipe(data, cached, "room"), self.cards)
        self.assertIsNone(selected_recipe(data, cached, "solo"))
        self.assertIsNone(selected_recipe({}, cached, "ranked"))
        self.assertIsNone(selected_recipe(data, {501: cached[501]}, "ranked"))

    def test_mode_specific_deck_takes_precedence_over_an_old_cached_list(self):
        info = dict(deck_id=12, deck=encode([30, 40], []), possession=True)
        data = {"Room": dict(deck_info=info), "Solo": dict(deck_info=info), "Deck": {"maindeck_id": 7}}
        cached = {12: ([20, 10], [30]), 7: ([40], [])}
        self.assertEqual(selected_recipe(data, cached, "room"), encode([30, 40], []))
        self.assertEqual(selected_recipe(data, cached, "solo"), encode([30, 40], []))
        self.assertEqual(selected_recipe(data, cached, "ranked"), encode([40], []))
        info["possession"] = False
        self.assertIsNone(selected_recipe(data, cached, "solo"))

    def test_mismatched_first_packet_cannot_post_even_an_unarmed_frame(self):
        table = Table("first", encode([10] * 43, [20] * 15))
        table.me = 1
        info = {("lp", 1): 8000}
        places = {(1, 13): dict(count=5), (1, 14): dict(count=15), (1, 15): dict(count=35)}
        state = SimpleNamespace(info=info, place=places)
        with self.assertRaisesRegex(OutOfSync, "40.*43"):
            table.check_opening(state, {}, {})
        places[1, 15]["count"] = 0
        with self.assertRaisesRegex(OutOfSync, "中途"):
            table.check_opening(state, {}, {})
        places[1, 15]["count"] = 38
        with patch.object(Cards, "load", return_value=self.cards):
            at = {1 | (13 << 8): 6, 14 << 8: 7}
            table.check_opening(state, at, {6: {"id": 40}, 7: {"id": 9999999}})
            with self.assertRaisesRegex(OutOfSync, "YDK"):
                table.check_opening(state, at, {6: {"id": 30}})

    def test_opening_ignores_opponent_recipes_and_unseen_identities(self):
        deck = encode([10, 20], [10])

        def scene(other):
            return dict(
                my_player=1,
                cards=[
                    dict(player=p, locate=z, index=0, card_id=i)
                    for p, z, i in [(1, 13, 40), (1, 14, 50), (0, 13, other), (0, 14, other)]
                ],
            )

        a = opening_artwork(deck, scene(2), 1, self.cards)
        self.assertEqual(a, opening_artwork(deck, scene(99999), 1, self.cards))
        self.assertEqual(a, encode([40, 20], [50]))
        self.assertEqual(self.cards.md_key(a), self.cards.md_key(deck))
        with self.assertRaises(OutOfSync):
            opening_artwork(encode([20], [10]), scene(2), 1, self.cards)

    def test_room_rejects_an_ambiguous_own_opening(self):
        main = list(CARDS.md)[:3]
        codes = [CARDS.md[i] for i in main]
        decks = [dict(name=str(j), main=[codes[0], j], extra=[]) for j in codes[1:]]
        host = Host(CARDS, log=lambda *_: None)
        host.there = lambda _: True
        host.entries = {"local": dict(enumerate(decks))}
        duel = SimpleNamespace(number=1, deck=None, told=False, record=lambda **_: None)
        said = {
            "frame": {
                "board": {
                    "my_player": 0,
                    "cards": [dict(player=0, locate=13, card_id=main[0]), dict(player=1, locate=13, card_id=main[1])],
                }
            }
        }
        host.fit(duel, said)
        self.assertIsNone(duel.deck)
        chosen = decks[1]
        host.fit(duel, dict(said, deck_key=CARDS.deck_key(chosen["main"], [])))
        self.assertIs(duel.deck, chosen)
        self.assertNotEqual(CARDS.deck_key(codes, []), CARDS.deck_key(codes[:1], codes[1:]))
        self.assertNotEqual(CARDS.deck_key(codes, []), CARDS.deck_key(codes + codes[:1], []))

    def test_follower_boundary(self):
        def start(opponent):
            client = Process.__new__(Process)
            client.started = False
            client._exchange = Mock(return_value={"started": True})
            client.start(dict(encode([11, 13], [15]), opponent=opponent), 0, True, (40, 15))
            return client._exchange.call_args.kwargs

        self.assertEqual(start([3]), start([87654, 11]))
        self.assertEqual(set(start([])), {"deck", "me", "first", "counts", "room"})
        self.assertEqual(start([])["deck"], encode([11, 13], [15]))

    def test_negative_evidence_does_not_cycle(self):
        m = Mock()
        m.cursor, m.excluded, m.cards = 48, {}, {1: MONSTER, 3: MONSTER}
        m.card.side_effect = m.cards.__getitem__
        m.name.side_effect = m.cards.__setitem__
        m.loose.side_effect = lambda i: i == 1
        m.back_row.side_effect = lambda c: c != MONSTER
        m.book.must.return_value = None
        self.assertTrue(Mend.exclude(m, [1, 3]))
        self.assertTrue(Mend.exclude(m, [1, 3]))
        self.assertFalse(Mend.exclude(m, [1, 3]))
        self.assertEqual(m.name.call_count, 1)
        self.assertEqual(m.cards[3], MONSTER)


class Transport(unittest.TestCase):
    def test_stopping_after_hover_cannot_click_or_reacquire_focus(self):
        driver = Mock()
        check = Mock()
        win = CheckedInput(driver, check)
        win.move_to(40, 50)
        check.side_effect = RoomEnded("stopped")
        for send in (lambda: win.move_to(90, 95), win.left_click, win.right_click,
                     lambda: win.ensure_foreground(122), lambda: win.wheel(1, 2, 1)):
            with self.assertRaises(RoomEnded):
                send()
        driver.move_to.assert_called_once_with(40, 50)
        driver.ensure_foreground.assert_not_called()
        driver.right_click.assert_not_called()
        driver.left_click.assert_not_called()
        driver.wheel.assert_not_called()

    def test_stopping_in_a_scroll_prevents_the_remaining_steps(self):
        driver, check = Mock(), Mock(side_effect=[None, InterruptedError()])
        with self.assertRaises(InterruptedError):
            CheckedInput(driver, check).wheel(8, 9, -1, steps=5, step_delay=0)
        driver.wheel.assert_called_once_with(8, 9, -1, steps=1)

    def test_hotkey_stops_engine_delivery_for_only_the_current_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "stops").mkdir()
            with patch.dict("os.environ", DUELFRAME_SESSION="a" * 32):
                with Link(11, "room", "engine", folder / "links") as link:
                    self.assertEqual(link.config["control"], "a" * 32)
                    first = link.id
                with Link(11, "ranked", "engine", folder / "links") as link:
                    self.assertNotEqual(first, link.id)
                    (folder / "stops" / link.config["control"]).touch()
                    with self.assertRaises(InterruptedError):
                        link.send("command", {"seq": 1})
                    self.assertFalse((link.folder / "command.json").exists())
            with patch.dict("os.environ", DUELFRAME_SESSION="b" * 32):
                with Link(11, "solo", "mouse", folder / "links") as following:
                    following.send("reply-1", {"seq": 1})
                    self.assertEqual(following.read("reply-1"), {"seq": 1})

    def test_room_damage_timing_belongs_to_the_activation_log_row(self):
        room = Room(0)
        room.s.info["phase"] = 3
        seat = engine.Seat(room, engine.Public(room), 0, "test")
        seat.told = 7
        room.s.take(STEP, struct.pack(">BII", 3, 2, 2))
        seat.event("CardHappen", 0, 44, 0, 0)
        self.assertEqual(seat.battle_steps, [[7, 2, 0]])
        room.s.take(STEP, struct.pack(">BI", 1, 3))
        seat.event("CardHappen", 0, 44, 0, 0)
        room.s.take(STEP, struct.pack(">BI", 2, 4))
        seat.event("CardHappen", 0, 55, 0, 0)
        room.s.take(STEP, struct.pack(">BI", 2, 0))
        seat.event("CardHappen", 0, 55, 0, 0)
        room.s.info["phase"] = 4
        seat.event("CardHappen", 0, 66, 0, 0)
        seat.board = lambda: {}
        self.assertEqual(seat.terminal(1, 1)["battle_steps"], [[7, 2, 0], [8, 3, 2], [9, 3, 4]])

    def test_opening_timing_waits_for_the_client_before_posting(self):
        for value in (0, 1):
            hand = Clicks.__new__(Clicks)
            hand.net, hand.tend, hand.say = Mock(items=deque(), shown=False), Mock(), Mock()
            hand.counts, hand.patience = Counter(), 2
            receipt = ("answer", RESULT, [value])

            def arrive(wait=0):
                if wait:
                    hand.net.items.append(receipt)

            hand.net.pump.side_effect = arrive
            self.assertEqual(hand.automatic(), value)
            self.assertEqual(hand.counts["automatic timing"], 1)
            self.assertEqual(hand.answer(), receipt[1:])
            hand.tend.assert_called_once()

    def test_opening_timing_dialog_can_still_be_answered_by_the_agent(self):
        hand = Clicks.__new__(Clicks)
        hand.net, hand.tend, hand.say = Mock(items=deque(), shown=True), Mock(), Mock()
        hand.counts, hand.patience = Counter(), 2
        hand.prompt = Mock(return_value=SimpleNamespace(kind="CHECK_TIMING", options=[SimpleNamespace(action_type="dialog")]))
        self.assertIsNone(hand.automatic())
        self.assertEqual(hand.counts["automatic timing"], 0)
        hand.prompt.side_effect = lambda: hand.net.items.append(("answer", RESULT, [0])) or hand.prompt.return_value
        self.assertEqual(hand.automatic(), 0)

    def test_an_explicit_end_on_a_revealed_hand_is_not_an_empty_card_selection(self):
        hand = Clicks.__new__(Clicks)
        hand.room, hand.a, hand.reader, hand.ours = SimpleNamespace(me=1), Mock(), Mock(), Mock()
        p = SimpleNamespace(kind="SELECT_LIST", signature="hand", options=[], min_select=1, list_type="BlindSelect")
        hand.prompt = Mock(return_value=p)
        plan = [dict(api="finish", args=[])]
        hand.rows, hand.say = plan, Mock()
        move = hand.move(p, ("WaitInput", 8, 0, 3), plan)
        self.assertEqual(move, dict(finish=True))
        panel, button, hud = Mock(), Mock(), Mock()
        panel.try_get.side_effect = {"m_DecideButton": button}.get
        hud.try_get.side_effect = {"cardSelectionList": panel}.get
        hand.a._get_live_roots.return_value = None, None, hud, None
        hand.a._click_button.return_value = True, "OK"
        self.assertTrue(hand.execute(p, move).ok)
        hand.a.execute.assert_not_called()
        self.assertIs(hand.a._click_button.call_args.args[1], button)
        panel.try_get.side_effect = {"m_CloseButton": button}.get
        self.assertEqual(hand.end_button(p), ("m_CloseButton", button))
        hand.rows = [*plan, dict(api="target")]
        self.assertIsNone(hand.end_button(p))
        hand.prompt.return_value = SimpleNamespace(kind="SELECT_LIST", signature="new")
        self.assertFalse(hand.execute(p, move).ok)
        self.assertEqual(hand.a._click_button.call_count, 1)

    def test_zero_additional_materials_confirm_through_close_once(self):
        hand = Clicks.__new__(Clicks)
        hand.room, hand.a, hand.reader, hand.ours = SimpleNamespace(me=0), Mock(), Mock(), Mock()
        prompt = SimpleNamespace(kind="SELECT_LIST", signature="current", list_type="Selectable",
                                 min_select=0, cancelable=True, options=[])
        hand.say, hand.prompt = Mock(), Mock(return_value=prompt)
        row = dict(api="multi", args=[])
        request = ("RunList", 0, 137, 0)
        self.assertEqual(engine.submit(None, "RunList", 137, row),
                         engine.submit(None, "RunList", 137, dict(api="pass", args=[])))
        move = hand.move(prompt, request, [row])
        self.assertEqual(move, dict(empty=True))
        panel, okay, close, hud = Mock(), Mock(), Mock(), Mock()
        okay.try_get.return_value = False
        panel.try_get.side_effect = {"m_DecideButton": okay, "m_CloseButton": close}.get
        hud.try_get.side_effect = {"cardSelectionList": panel}.get
        hand.a._get_live_roots.return_value = None, None, hud, None
        hand.a._click_button.return_value = True, "OK"
        self.assertTrue(hand.execute(prompt, move).ok)
        self.assertEqual(hand.a._click_button.call_args.args[1:3], (close, "ListClose"))
        prompt.cancelable = False
        self.assertFalse(hand.execute(prompt, move).ok)
        self.assertEqual(hand.move(prompt, request, [row]), dict(indices=[]))
        prompt.cancelable = True
        prompt.list_type = "SelUpTo"
        self.assertEqual(hand.move(prompt, request, [row]), dict(indices=[]))
        self.assertEqual(hand.a._click_button.call_count, 1)
        hand.a.execute.assert_not_called()

    def test_an_event_crossing_queues_is_read_once_regardless_of_delay(self):
        source = Snapshot()
        self.assertTrue(source.received("app_queue", (7, 8)))
        for i in range(300):
            self.assertTrue(source.received("evlist", (11, i)))
        self.assertFalse(source.received("evlist", (7, 8)))
        self.assertTrue(source.received("evlist", (7, 9)))
        self.assertFalse(source.received("app_queue", (7, 9)))
        self.assertTrue(source.received("app_queue", (7, 9)))
        self.assertTrue(source.received("app_queue", (7, 9)))

    def test_the_room_result_is_relative_to_the_local_seat(self):
        for me, local, expected in [(0, 1, 1), (1, 1, 2), (1, 2, 1), (1, 3, 3)]:
            table = Table("room")
            table.me, table.over, table.seat = me, (local, 1), Mock()
            rows = [["DuelEnd", local, 1, 0, 0]]
            table.seat.terminal.return_value = dict(log=list(rows))
            result = table.terminal()
            self.assertEqual(result["log"][-1][1], expected)
            self.assertEqual(rows[0][1], local)
            table.seat.terminal.assert_called_once_with(expected, 1)

    def test_room_envelope_counts_are_distinct_from_the_commands(self):
        table = Table("room")
        table.room = Room(0)
        clock = struct.pack(">B4i", CLOCK, 0, 2, 0, 0)
        self.assertFalse(list(table.packet(clock)))
        self.assertFalse(list(table.packet(clock + clock)))
        self.assertEqual(table.transport, dict(packets=2, commands=3, clock_only=2, type_7=3))
        table.take = Mock(side_effect=TimeoutError("input"))
        with self.assertRaises(TimeoutError):
            list(table.packet(struct.pack(">B4i", INPUT, 4, 6, 0, 0) + clock))
        self.assertEqual(table.transport, dict(packets=3, commands=5, clock_only=2, type_0=1, type_7=4))

    def test_summon_chance_is_a_complete_command_without_a_selection_word(self):
        def command(kind):
            return struct.pack(">B4i", INPUT, 4, kind, 0, 0)

        next_event = struct.pack(">B4i", EFFECT, 3, 1, 0, 0)
        summon = command(6)
        self.assertEqual(chain(summon, 0, 17), ([(0, INPUT, (4, 6, 0, 0), None)], 17))
        rows, end = chain(summon + next_event, 0, 34)
        self.assertEqual((end, [r[0] for r in rows]), (34, [0, 17]))
        for kind in (8, 9):
            plain = command(kind)
            with self.assertRaisesRegex(ValueError, f"view 4, act {kind}"):
                list(Table("local").packet(plain))
            rows, end = chain(plain + struct.pack(">i", 5), 0, 21)
            self.assertEqual((end, rows[0][-1]), (21, {"extra": 5}))
            self.assertEqual(chain(plain + next_event, 0, 17), ([], 0))

    def test_the_client_advanced_while_reading_the_screen_or_choosing_a_zone(self):
        for during, event, want in (("screen", ("packet", b"x", 1), ()), ("zone", ("answer", PHASE, [5]), (PHASE, [5]))):
            hand = Clicks.__new__(Clicks)
            hand.a, hand.net, hand.counts = Mock(), Mock(items=deque(), shown=True), Counter()
            hand.tend, hand.ours, hand.patience = Mock(), Mock(), 2

            def screen():
                if during == "screen":
                    hand.net.items.append(event)
                return SimpleNamespace(signature="prompt", kind="IDLE")

            def zone(*args):
                hand.net.items.append(event)
                return dict(index=0)

            hand.prompt, hand.move = screen, Mock(side_effect=zone)
            self.assertEqual(hand.do(("WaitInput", 2, 0, 2), [], [], None), want)
            self.assertEqual(hand.move.call_count, int(during == "zone"))
            hand.a.execute.assert_not_called()
            self.assertEqual(list(hand.net.items), [event] if during == "screen" else [])

    def test_reposition_uses_the_room_zone_even_if_the_hud_omits_the_card(self):
        hand = Clicks.__new__(Clicks)
        hand.mode, hand.room, hand.ours = ROOM, Mock(me=1), Mock()
        hand.reader, hand.a, hand.advanced = Mock(_pid=7), Mock(), Mock(return_value=False)
        hand.a._exec_card_command.return_value = True, ""
        ask = ("WaitInput", 2, 0, 2)
        hand.room.at.return_value = 71
        hand.room.card.return_value = 55
        hand.room.DuelGetCardFace.return_value = 1
        for command, name in ((9, "TurnAtk"), (10, "TurnDef")):
            # The neighboring monster also offers this operation.
            seen = SimpleNamespace(uid=73, pos_id=3, index=0, meta={"cmd_bit": name})
            prompt = SimpleNamespace(kind="IDLE", act_type=2, signature="open", options=[seen])
            hand.prompt = Mock(return_value=prompt)
            hand.room.DuelComGetCommandMask.return_value = 1 << command
            row = dict(api="command", args=[1, 2, 0, command], card_id=55)
            move = hand.move(prompt, ask, [row])
            self.assertEqual(move, {"reposition": [2, 71, 55, command]})
            self.assertTrue(hand.execute(prompt, move).ok)
            call = hand.a._exec_card_command.call_args
            target = call.args[1]
            self.assertEqual((target.pos_id, target.uid, target.meta["cmd_bit"]), (2, 71, name))
            self.assertFalse(call.kwargs["retry"])
            self.assertIsNone(hand.move(prompt, ask, [dict(row, card_id=77)]))
            self.assertIsNone(hand.move(prompt, ask, [dict(row, args=[0, 2, 0, command])]))
            hand.room.DuelComGetCommandMask.return_value = 0
            self.assertIsNone(hand.move(prompt, ask, [row]))
            with self.assertRaisesRegex(ValueError, "changed"):
                hand.execute(prompt, move)
        self.assertEqual(hand.a._exec_card_command.call_count, 2)
        hand.a.execute.assert_not_called()

    def test_a_placement_overlay_cannot_issue_the_hand_command_twice(self):
        hand = Clicks.__new__(Clicks)
        hand.net, hand.counts, hand.say = Mock(shown=True), Counter(), Mock()
        hand.tend, hand.ours, hand.patience = Mock(), Mock(), 2
        hand.answer = Mock(side_effect=[None, None, None, ()])
        hand.advanced, hand.agree = Mock(return_value=False), Mock(return_value=False)
        hand.prompt = Mock(side_effect=[SimpleNamespace(signature=str(i), kind=kind, dialog_type="", list_type="",
                              act_type=2, min_select=1, max_select=1, cancelable=False, options=[])
                              for i, kind in enumerate(("IDLE", "SELECT_PLACE", "IDLE"))])
        hand.move = Mock(return_value=dict(index=0))
        hand.execute = Mock(return_value=SimpleNamespace(ok=True, chosen_label="select", message="", steps=["click"]))
        self.assertEqual(hand.do(("WaitInput", 2, 0, 2), [], [], None), ())
        self.assertEqual([call.args[0].kind for call in hand.execute.call_args_list], ["IDLE", "SELECT_PLACE"])

    def test_field_list_binds_a_button_to_its_hand_slot_even_if_the_names_are_equal(self):
        def item(slot):
            data = 13 << 1 | slot << 6
            parts = {"bitVec": SimpleNamespace(try_any=lambda *args: data)}
            for key, offset, mask in (("player", 0, 1), ("position", 1, 31), ("index", 6, 255)):
                parts[key] = SimpleNamespace(try_any={"offset": offset, "mask": mask}.get)
            fields = dict(cardstatus=SimpleNamespace(get=parts.__getitem__), dataSource=1)
            return SimpleNamespace(try_get=fields.get, try_any=lambda *args, **kw: 0)

        def offered(indices):
            options = [SimpleNamespace(uid=uid, index=i, cid=44, meta=dict(ui_idx=i)) for i, uid in enumerate((20, 31))]
            prompt = SimpleNamespace(kind="SELECT_LIST", list_type="SelUpTo", signature="same", options=options)
            panel = Mock()
            panel.try_get.return_value.as_list.return_value = [item(k) for k in indices]
            bind_list(prompt, panel)
            return prompt

        hand = Clicks.__new__(Clicks)
        hand.room, hand.mode, hand.subject = SimpleNamespace(me=0), ROOM, Mock(return_value=20)
        ask = ("WaitInput", 8, 0, 0)
        plan = [dict(api="target", args=[0, 13, 0, 12], card_id=44)]
        reverse, straight = offered([2, 0]), offered([0, 2])
        self.assertEqual(hand.move(reverse, ask, plan), dict(indices=[1]))
        self.assertEqual(hand.move(straight, ask, plan), dict(indices=[0]))
        self.assertNotEqual(reverse.signature, straight.signature)
        self.assertIsNone(hand.move(offered([2, 1]), ask, plan))
        self.assertIsNone(hand.move(offered([0, 0]), ask, plan))

    def test_a_list_with_copies_follows_the_visible_identity(self):
        hand = Clicks.__new__(Clicks)
        hand.room, hand.say, hand.mode = SimpleNamespace(me=0), Mock(), ROOM
        hand.subject = Mock(return_value=31)
        hand.places = Mock(return_value=[(0, 13, 0), (0, 13, 1)])
        options = [SimpleNamespace(uid=uid, index=i, cid=44) for i, uid in enumerate((20, 31))]
        prompt = SimpleNamespace(kind="SELECT_LIST", options=options)
        ask, plan = ("WaitInput", 8, 0, 2), [dict(api="target", args=[0, 13, 0, 0], card_id=44)]
        self.assertEqual(hand.move(prompt, ask, plan), dict(indices=[1]))
        hand.subject.return_value = 19
        self.assertIsNone(hand.move(prompt, ask, plan))
        hand.places.return_value = []
        options[0].uid = options[1].uid = 0
        self.assertIsNone(hand.move(prompt, ask, plan))
        options[0].cid = 33
        self.assertEqual(hand.move(prompt, ask, plan), dict(indices=[1]))

    def test_modes_are_explicit(self):
        ctx = Mock()
        ctx.get_class().get.return_value = None
        self.assertFalse(local_mode(ctx,ROOM))
        engine = ctx.get_class().get.return_value = Mock()
        engine.get.return_value = None
        with self.assertRaises(ValueError):
            local_mode(ctx,ROOM)
        for actual in [0, 1, 2, 3, 6, 9, 10, 11]:
            engine.get.return_value = actual
            for wanted in (ROOM, SOLO, RANKED, 1):
                self.assertEqual(local_mode(ctx, wanted), wanted in (10, 9, 3) and actual == wanted)

    def test_circular_queue(self):
        collection, array = Mock(), Mock()
        values = {"_size":3, "_head":3, "_array":array}
        collection.get.side_effect = values.__getitem__
        array.array_len.return_value = 4
        array.at.side_effect = lambda x: x
        self.assertEqual(entries(collection), [3, 0, 1])
        values["_size"] = 5
        with self.assertRaises(ValueError):
            entries(collection)

    def test_response_identity(self):
        service = Service("http://127.0.0.1:19441")
        q = dict(duel="a", seq=21, armed=True, frame=dict(choices=[{}]))
        response = Mock(status=200)
        with patch("duelframe.live.session.HTTPConnection") as client:
            client.return_value.getresponse.return_value = response
            for d, seq, row in [("b", 21, 0), ("a", 20, 0), ("a", 21, True), ("a", 21, -1), ("a", 21, None)]:
                response.read.return_value = json.dumps(dict(duel=d, seq=seq, index=row))
                with self.assertRaises(OutOfSync):
                    service(q)
            response.read.return_value = b'{"duel":"a","seq":21,"index":0}'
            self.assertEqual(service(q), 0)

    def test_scoped_plugin_link(self):
        with tempfile.TemporaryDirectory() as folder:
            with Link(23, "room", "engine", folder) as link:
                with self.assertRaises(RuntimeError):
                    with Link(23, "solo", "mouse", folder):
                        self.fail()
                link.send("reply-1", {"seq": 1})
                self.assertEqual(link.read("reply-1"), {"seq": 1})
                self.assertIsNone(link.read("reply-1"))
            self.assertFalse(list(Path(folder).iterdir()))

    def test_receipts(self):
        command = sends("WaitInput", 7, dict(api="target", args=[0, 14, 2, 12]))
        self.assertEqual(command, (COMMAND, [0, 14, 3, 12]))
        self.assertFalse(fits(command, (COMMAND, [0, 14, 2, 12])))
        self.assertFalse(fits((None, None), (PHASE, [5])))
        self.assertTrue(fits((RESULT, [0]), (RESULT, [0])))
        from duelframe.live.packets import CANCEL, LIST
        zero = sends("RunList", 137, dict(api="multi", args=[]))
        skip = sends("RunList", 39, dict(api="pass", args=[]))
        self.assertTrue(fits(zero, (LIST, {"multi": True, "res": []})))
        for expected in (zero, skip):
            self.assertTrue(fits(expected, (RESULT, [0])))
            for got in ((LIST, {"multi": True, "res": [1]}), (LIST, {"multi": False, "res": 0}),
                        (RESULT, [1]), (CANCEL, [1])):
                self.assertFalse(fits(expected, got))

    def test_stop_before_plugin_attaches(self):
        with tempfile.TemporaryDirectory() as folder:
            with Link(11, "room", "engine", folder) as link:
                link.send("listening", dict(link.config, session="another-session"))
                with self.assertRaises(RuntimeError):
                    link.connect(lambda: None)
                link.send("listening", link.config)
                link.connect(lambda: None)

    def test_room_direct_acknowledges_one_decision(self):
        hand = Mock(counts=Counter(), mode=ROOM)
        hand.reader._pid = 11
        hand.room = SimpleNamespace(me=0)
        hand.net.shown = True
        hand.patience = 10
        hand.answer.side_effect = [None, None, (PHASE, [5])]
        row = dict(api="phase", args=[5])
        with tempfile.TemporaryDirectory() as folder:
            direct = Direct(hand, folder)
            with direct.link as link:
                link.send("ready", dict(mode="room", me=0))
                link.send("accepted-1", dict(seq=1))
                reply = direct.do(("WaitInput", 2, 0, 2), [row], [row], (PHASE, [5]))
                self.assertEqual(reply, (PHASE, [5]))
                self.assertEqual(hand.counts["submitted"], 1)
                hand.ours.assert_called_once_with()
                hand.do.assert_not_called()

    def test_room_engine_checks_local_seat_before_sending(self):
        hand = Mock(counts=Counter(), mode=ROOM, room=SimpleNamespace(me=0))
        hand.reader._pid = 11
        with tempfile.TemporaryDirectory() as folder:
            direct = Direct(hand, folder)
            with direct.link as link:
                link.send("ready", dict(mode="room", me=1))
                with self.assertRaisesRegex(OutOfSync, "another seat"):
                    direct.tend()
                self.assertIsNone(link.read("command"))
                hand.tend.assert_not_called()

    def test_room_engine_leaves_draw_to_plugin_and_moves_pointer(self):
        hand = Clicks.__new__(Clicks)
        hand.toggled, hand.engine = True, True
        hand.reader = SimpleNamespace(_pid=23)
        hand.tended = hand.moved = 0
        hand.looked, hand.room = float("inf"), object()
        hand.mode, hand.net, hand.a, hand.say = ROOM, Mock(), Mock(), Mock()
        hand.told_of, hand.counts = None, Counter()
        hand.in_room = Mock(return_value=True)
        hand.a._get_live_roots.return_value = (None, Mock(), None, None)
        hand.a._get_live_roots.return_value[1].try_get.return_value = 0
        hand.a._draw_wait_phase.return_value = 1
        hand.a._exec_draw.return_value = True, ""
        hand.a.win.get_client_geometry.return_value = (1, 2, 1280, 720)
        with patch("duelframe.live.clicks.time.sleep"), patch("duelframe.live.clicks.time.monotonic", return_value=35):
            hand.tend()
            hand.tend()
        hand.a._exec_draw.assert_not_called()
        self.assertEqual(hand.counts, {"moved": 1})
        self.assertEqual(hand.a.win.move_to.call_count, 3)
        hand.a.execute.assert_not_called()

    def test_solo_with_and_without_clicks(self):
        board = dict(my_player=1, turn_player=1, turn=0, phase=2, lp=[8000, 8000])
        row = dict(api="phase", args=[5])
        q = dict(duel="D", seq=1, armed=True, events=[], frame=dict(board=board, choices=[row]))
        end = dict(
            q,
            seq=2,
            armed=False,
            events=[dict(name="Submitted", request=1, choice=0), dict(name="Outcome", result="Win"), dict(name="Detached")],
        )
        for mode in ["engine", "mouse"]:
            link, hand = Mock(), Mock(counts=Counter(), room=None)
            hand.hold.side_effect = lambda ready, seconds: Clicks.hold(hand, ready, seconds)
            service = Mock(timeout=1, side_effect=[0, None])
            data = {"ready": dict(me=1, mode="solo"), "frame-1": q, "frame-2": end}

            def read(name):
                return data.pop(name, None)

            def sent(name, value):
                if name == "reply-1" and mode == "mouse":
                    data["mouse-1"] = dict(row=row, view="WaitInput", kind=2)

            link.read.side_effect, link.send.side_effect = read, sent
            with patch("duelframe.live.solo.pointer") as click:
                result = exchange(link, hand, service, Mock(), mode, Mock())
                self.assertEqual(click.call_count, int(mode == "mouse"))
                self.assertEqual((result["decisions"], result["frames"]), (1, 2))
                self.assertEqual(link.send.call_count, 2)

    def test_solo_shadow_receives_only_the_observed_request_then_the_receipt(self):
        local = next(iter(CARDS.md))
        process, journal = Mock(), Mock()
        process.question.return_value = dict(seq=2, needs=["opens"], ahead=dict(opens={"0": [21]}))
        shadow = SoloShadow(process, encode([local], []), journal, Mock())
        mine, other = [0] * 18, [0] * 18
        mine[13] = 1
        other[13:16] = 5, 10, 35
        board = dict(
            my_player=1,
            turn=0,
            turn_player=0,
            counts=[other, mine],
            cards=[dict(player=1, locate=13, card_id=local, index=0)],
        )
        q = dict(
            duel="solo",
            facts_version=9,
            seq=2,
            armed=True,
            facts=dict(log=[], log_at=0, ask=["WaitInput", 4, 0, 2]),
            frame=dict(
                board=board,
                window="WaitInput",
                subtype=4,
                gate="HUD",
                choices=[dict(api="command", args=[1, 13, 0, 3], own_deck_candidate=False)],
            ),
        )
        got = shadow.observe(q)
        process.start.assert_called_once_with(encode([local], []), 1, True, (40, 10), room=False)
        self.assertEqual(got["facts"]["opens"], {"0": [21]})
        self.assertNotIn("opens", process.question.call_args.args[0]["facts"])
        self.assertIsNone(process.question.call_args.args[0]["frame"]["gate"])
        self.assertIsNone(journal.call_args_list[0].kwargs["decks"][0])
        process.answer.assert_not_called()
        with self.assertRaises(OutOfSync):
            shadow.confirm(1, 0)
        shadow.confirm(2, 0)
        process.answer.assert_called_once_with(2, row=0)
        outcome = dict(result="Lose", finish=1)
        process.finish.return_value = dict(through_end=True, questions=1, rows=1)
        terminal = dict(log_at=0, log=[["DuelEnd", 1, 1, 0, 0]], throws=[])
        with self.assertRaises(OutOfSync):
            shadow.finish(dict(terminal, lost=1), board, outcome)
        with self.assertRaises(OutOfSync):
            shadow.finish(terminal, board, dict(outcome, result="Win"))
        shadow.finish(terminal, board, outcome)
        process.finish.assert_called_once_with(dict(terminal, board=board, result=1, finish=1))

    def test_replay_measures_the_current_shadow_independently_of_recorded_counts(self):
        q = dict(seq=1, frame={}, facts=dict(log_at=0, log=[]), row=0, stats=dict(alternate_responses=9))
        with patch("duelframe.shadow.audit.Follower") as factory:
            factory.return_value.question.return_value = {}
            factory.return_value.finish.return_value = dict(questions=1, rows=0, stats=dict(
                decision_points=7, branched_points=2, alternate_responses=3))
            result = audit_seat(".", {}, 0, True, (40, 15), True, [q], False, lambda: False)
        self.assertTrue(result["complete"])
        self.assertEqual((result["decision_points"], result["branched_points"], result["alternate_responses"]), (7, 2, 3))

    def test_replay_excludes_oracle_and_rejects_missing_rows(self):
        q = dict(seq=1, frame={}, facts=dict(log_at=1, log=[], opens={"0": [1]}), row=0)
        with patch("duelframe.shadow.audit.Follower") as factory:
            result = audit_seat(".", {}, 0, True, (40, 15), True, [q], False, lambda: False)
            self.assertFalse(result["complete"])
            factory.return_value.question.assert_not_called()
            q["facts"]["log_at"] = 0
            factory.return_value.question.return_value = dict(needs=["opens"], ahead={})
            result = audit_seat(".", {}, 0, True, (40, 15), True, [q], True, lambda: False)
            self.assertFalse(result["complete"])
            prompt = factory.return_value.question.call_args.args[0]
            self.assertNotIn("row", prompt)
            self.assertNotIn("opens", prompt["facts"])
