"""Single-seat effect conversion and SDK protocol tests."""
import json
import unittest
from types import SimpleNamespace
from unittest import mock

from duelframe import Cards
from duelframe.room import record, wire
from duelframe.room.ask import Question
from duelframe.room.field import Card, Field
from duelframe.room.seat import Seat
from duelframe.room.tell import Teller

CARDS = Cards.load()


class EffectTables(unittest.TestCase):
    def test_order_and_effects_require_the_same_catalog_and_scripts(self):
        from duelframe.md import view

        self.assertTrue(view.tables()[0]["ordered"])
        order = json.loads(view.ORDER.read_text())
        for field in ("cards", "scripts"):
            stale = {**order, "source": {**order["source"], field: "different"}}
            with mock.patch.object(view, "ORDER") as path:
                path.read_text.return_value = json.dumps(stale)
                with self.assertRaisesRegex(ValueError, "effect order"):
                    view.tables()


class Counters(unittest.TestCase):
    def test_effect_descriptions_against_native_chain_packets(self):
        """Seat-visible MSG_CHAINING from ygopro-core 32a757cf, Master Rule 5.
        Samples cover a hand discard, an attack trigger registered after
        a Synchro Summon and a literal description in a Lua helper."""
        from duelframe.md.view import Converter, tables

        reader = Converter(CARDS, *tables())
        for code, number, player, zone, packet in (
            (88686573, 11, 0, 16, "46ed3f490500100005001000d0fe935401"),
            (77075360, 12, 1, 2, "46a013980401040201010402013a814901"),
            (84257883, 14, 1, 0, "465bac0505010400010104000a00000001"),
        ):
            with self.subTest(code=code):
                mid = next(mid for mid, value in CARDS.md.items() if value == code)
                teller = Teller(CARDS)
                teller.out, teller.field = [], Field(0)
                teller.field.put(Card(code), player, zone, wire.OPEN if zone == 16 else 1)
                teller.made = [dict(row=[0] * 23 + [1], side=player, text=reader.text(mid, number))]
                teller.CardHappen(0, 1 << 14 | zone << 1 | player, mid, number << 16, mid)
                self.assertEqual(teller.out, [bytes.fromhex(packet)])

    def test_a_literal_script_description_is_not_a_card_text_index(self):
        mid = next(m for m, code in CARDS.md.items() if code == 84257883)
        question = Question.__new__(Question)
        question.tell, question.convert = Teller(CARDS), SimpleNamespace(window=True)
        question.now = SimpleNamespace(semantic=[[0, 0, 84257883]])
        question.aux = [[0] * 7]
        question.facts = dict(asking=dict(card=mid, effect=14))
        self.assertEqual(question.lines(0), [(10, ())])
        self.assertEqual(question.tell.system_description(mid, 12), 0)

    def test_a_returned_effect_source_keeps_its_actual_extra_deck_sequence(self):
        question = Question.__new__(Question)
        field = Field(0)
        field.pile(1, 14).extend([Card(11), Card(22), Card(44)])
        field.pile(0, 14).append(Card(44))
        question.me = 1
        question.tell = SimpleNamespace(field=field, cards=SimpleNamespace(art={45: 44}), kind=lambda code: 0x40)
        self.assertEqual(question.lies(45), (1, wire.EXTRA, 2, wire.CLOSED))
        self.assertEqual(question.lies(22), (1, wire.EXTRA, 1, wire.CLOSED))

    def test_a_pending_effect_can_belong_to_an_attached_xyz_material(self):
        question = Question.__new__(Question)
        field = Field(1)
        field.zones[0, wire.MZONE, 5] = Card(27, wire.OPEN, under=[Card(17), Card(42)])
        field.pile(1, 14).extend([Card(31), Card(42)])
        question.me = 0
        question.tell = SimpleNamespace(field=field, cards=SimpleNamespace(art={43: 42}), kind=lambda code: 0x800000)
        self.assertEqual(question.lies(43), (0, wire.MZONE | wire.OVERLAY, 5, 1))
        self.assertEqual(question.lies(17), (0, wire.MZONE | wire.OVERLAY, 5, 0))

    def test_a_record_detects_multiple_prompts_in_one_send(self):
        prompt = wire.say(wire.SELECT_YESNO, "BI", 0, 1).hex()
        refresh = wire.say(wire.NEW_TURN, "B", 0).hex()
        for batches, bad in (([[refresh, prompt], [prompt]], 0), ([[refresh, prompt, prompt]], 1)):
            raw = [dict(request=dict(seq=8)), *[dict(news=b) for b in batches]]
            with mock.patch.object(record, "lines", return_value=raw):
                count, notes = record.check(None, CARDS)
            self.assertEqual((count["broken"], len(notes)), (bad, bad))

    def test_another_question_of_one_request_is_sent_once(self):
        seat = Seat.__new__(Seat)
        seat.open, seat.given, seat.waiting, seat.replies = SimpleNamespace(), None, [], []
        seat.asked = SimpleNamespace(messages=[b"first"], read=lambda data: (0, ()))

        def following(row):
            seat.asked = SimpleNamespace(messages=[b"second"], read=lambda data: None)
            seat.waiting.extend(seat.asked.messages)
            return seat.asked

        seat.take = following
        self.assertIs(seat.answer(b"yes"), seat.asked)
        self.assertEqual(seat.news(), [b"second"])
        # A selection that builds its next menu in place still sends it.
        def more(data):
            seat.asked.messages = [b"remaining"]

        seat.asked.read = more
        self.assertIs(seat.answer(b"pick"), seat.asked)
        self.assertEqual(seat.news(), [b"remaining"])
        self.assertEqual(seat.news(), [])

    def test_extra_deck_display_keeps_public_pendulums_out_of_the_main_deck(self):
        field = Field(0)
        pile = field.pile(1, 14)
        exposed = Card(77, wire.OPEN, status=8)
        pile.extend([Card(), Card(), exposed])
        question = Question.__new__(Question)
        question.me, question.places, question.messages = 0, {}, []
        question.tell = SimpleNamespace(me=0, field=field, player=lambda p: p, code=lambda c: c,
                                        slots={(1, 14, 2): field.place(exposed)}, cards=SimpleNamespace(art={}),
                                        kind=lambda c: 1 if c == 77 else 0x40)
        question.facts = dict(extra=[[1, 2, 77]])
        question.actions = [dict(api="pick", args=[i]) for i in range(3)]
        question.now = SimpleNamespace(semantic=[(15, 0, c, None, None, "pick", (i,))
                                                 for i, c in enumerate((44, 33, 77))])
        cards = question.listing([0, 1, 2])
        self.assertEqual([x[1:4] for x in cards], [(1, wire.EXTRA, i) for i in range(3)])
        self.assertEqual(cards[-1][-1], wire.OPEN)
        question.confirm(cards)
        self.assertEqual([x.code for x in pile], [44, 33, 77])
        self.assertIs(pile[2], exposed)
        self.assertEqual(question.messages, [wire.say(wire.CONFIRM_CARDS, "3B" + "I3B" * 2,
                         0, 0, 2, 44, 1, wire.EXTRA, 0, 33, 1, wire.EXTRA, 1)])
        # Merely sharing a name with an exposed card cannot turn a
        # partial list or a different pile into this Extra Deck.
        self.assertEqual(question.displayed_extra([1, 2]), {})
        question.actions[2]["candidate_pile"] = [1, 15]
        self.assertEqual(question.displayed_extra([0, 1, 2]), {})

    def test_a_displayed_extra_deck_and_its_subsequent_moves_use_the_same_slots(self):
        field = Field(0)
        pile = field.pile(1, 14)
        earlier = Card(4, status=8)
        pile.extend((earlier, Card(), Card(), Card()))
        field.reveal_extra(1, {0: 2})
        self.assertEqual([x.code for x in pile], [4, 0, 0, 0])
        field.reveal_extra(1, {0: 2, 1: 3, 2: 3, 3: 4})
        for card in (2, 3, 3):
            self.assertEqual(field.take(field.find(1, 14, 0, card))[2], 0)
        self.assertEqual(pile, [earlier])
        self.assertEqual(earlier.status, 8)

    def test_repeated_extra_reveal_reorders_the_list_but_not_the_sdk_slots(self):
        field = Field(0)
        pile = field.pile(1, 14)
        pile.extend([Card(44), Card(77), Card(33), Card(77)])
        question = Question.__new__(Question)
        question.me = 0
        question.tell = SimpleNamespace(me=0, field=field, player=lambda p: p)
        used = []
        rows = [question.unplaced(dict(candidate_pile=[1, 14]), code, i, used)
                for i, code in enumerate([77, 33, 77, 44])]
        self.assertEqual([r[2] for r in rows], [1, 2, 3, 0])
        self.assertEqual([x.code for x in pile], [44, 77, 33, 77])

    def test_partial_extra_display_reuses_known_slots_without_claiming_a_second_copy(self):
        t = Teller(SimpleNamespace(art={}, md={i: i for i in range(1, 8)}, stats={}))
        t.field, t.out = Field(0), []
        pile = t.field.pile(1, 14)
        pile.extend([Card(4), Card(), Card(), Card(), Card(), Card()])
        t.rows = [["CardLockon", 1, (i << 8) | 14, 2, code] for i, code in enumerate((1, 2, 3, 4))]
        t.CardLockon(0, *t.rows[0][1:])
        self.assertEqual([x.code for x in pile], [4, 1, 2, 3, 0, 0])
        self.assertEqual(t.out, [wire.say(wire.CONFIRM_CARDS, "3B" + "I3B" * 4,
                         0, 0, 4, 1, 1, wire.EXTRA, 1, 2, 1, wire.EXTRA, 2,
                         3, 1, wire.EXTRA, 3, 4, 1, wire.EXTRA, 0)])
        t.field.take(t.field.find(1, 14, 0, 1))
        used = set()
        for i, code in zip((3, 4, 1, 2, 0), (5, 6, 2, 3, 4)):
            obj = t.field.hidden_extra(1, code, used)
            self.assertIs(obj, pile[i])
            used.add(obj)
        self.assertEqual(used, set(pile))

    def test_disclosed_copies_keep_their_sdk_order_after_a_hand_shuffle(self):
        field = Field(0)
        pile = field.pile(1, 13)
        pile.extend(Card(code) for code in (3, 9, 6, 6))
        self.assertEqual(field.slots(1, 13, [6, 9, 6, 3]), [2, 1, 3, 0])

    def test_turning_a_monster_down_keeps_its_materials(self):
        tell = Teller(CARDS)
        tell.field, tell.slots, tell.out, tell.amended = Field(0), {}, [], []
        tell.board = dict(counts=[[0], [3]])
        materials = [Card(1), Card(2)]
        monster = Card(0, under=list(materials))
        tell.field.zones[1, wire.MZONE, 0] = monster
        tell.stands(1, 0, dict(card_id=0, face_up=False), {})
        self.assertEqual((monster.under, tell.amended), (materials, []))
        monster.under.pop()
        tell.board["counts"][1][0] = 2
        tell.stands(1, 0, dict(card_id=0, face_up=False), {})
        self.assertEqual((monster.under, tell.amended), (materials[:1], []))

    def test_hidden_slots_stay_anonymous_when_visible_cards_change_order(self):
        field = Field(0)
        pile = field.pile(1, 17)
        pile.extend(Card(code) for code in (3, 9, 5, 6, 7))
        self.assertEqual(field.slots(1, 17, [0, 9, 0, 7, 6]), [0, 1, 2, 4, 3])
        self.assertEqual(field.slots(1, 17, [0, 9, 0, 3, 6]), [4, 1, 2, 0, 3])
        self.assertIsNone(field.slots(1, 17, [0, 9, 0, 7, 8]))

    def test_they_have_ygopro_s_numbers(self):
        tell = Teller(CARDS)
        self.assertEqual([tell.counter(*x) for x in ((0, 45819647), (75, 82359538), (61, 9279), (1, 1), (56, 0))], [0x1, 0x71, 0x1041, 1, 0x1002])


    def test_they_go_as_they_came(self):
        """Another card's link has resolved in between: the number stays the one they were put under."""
        tell, (number, code) = Teller(CARDS), next((k, v) for k, v in sorted(CARDS.md.items()) if v == 89631139)
        tell.field, tell.out, tell.slots = Field(0), [], {}
        tell.field.zones[0, wire.MZONE, 0] = Card(code, 1)
        for acting, counters in ((2561846, {"12": 2}), (45819647, {"12": 1}), (45819647, {})):
            tell.acting = acting
            tell.stands(0, 0, dict(card_id=number, face_up=True), dict(counters=counters))
        self.assertEqual([(body[0], int.from_bytes(body[1:3], "little"), int.from_bytes(body[6:8], "little")) for body in tell.out if body[0] in (wire.ADD_COUNTER, wire.REMOVE_COUNTER)],
                         [(wire.ADD_COUNTER, 0x100e, 2), (wire.REMOVE_COUNTER, 0x100e, 1), (wire.REMOVE_COUNTER, 0x100e, 1)])
