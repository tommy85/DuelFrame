"""Public movement paths retain identity when several copies are selected."""
from types import SimpleNamespace
import unittest

from duelframe import Cards
from duelframe.room import wire
from duelframe.room.field import Card, Field
from duelframe.room.seat import PublicMove, Standing
from duelframe.room.tell import Teller
from duelframe.shadow.engine import BANISHED, DECK, GRAVE, Seat
from duelframe.shadow.ledger import aims, target_links


def slot(zone, index=0, up=True):
    return zone * 2 + index * 64 + int(up) * 16384


class Departures(unittest.TestCase):
    def test_only_uninterrupted_open_stays_are_numbered(self):
        for zone, disclosed in ((GRAVE,True), (BANISHED,True), (BANISHED,False), (DECK,False)):
            with self.subTest(zone=zone, disclosed=disclosed):
                s = Seat(SimpleNamespace(card=lambda uid: 71), SimpleNamespace(told=[]), 1, "test")
                address = slot(zone,up=disclosed)
                s.event("CardMove",84,slot(2),address,0)
                s.event("CardMove",84,address,slot(3),0)
                expected = dict(name="CardMove")
                if disclosed:
                    expected.update(log_at=1, entry=1)
                self.assertEqual(s.events, [dict(name="CardMove"),expected])
                self.assertNotIn(84,s.log[1])

    def test_offset_validation_and_duplicate_receipts(self):
        state = Standing(Cards.load())
        event = dict(log_at=15,entry=8)
        state.moved(event)
        state.moved(event)
        with self.assertRaises(ValueError):
            state.moved(dict(event,entry=9))
        move = ["CardMove",0,slot(GRAVE),slot(1),71]
        row, = state.conversion_rows(15,[move])
        self.assertEqual(row,move)
        self.assertEqual(row.entry,8)
        state.moved(event)
        self.assertFalse(state.departures)
        for bad in (slot(DECK),slot(BANISHED,up=False),slot(2)):
            state = Standing(Cards.load())
            state.moved(event)
            with self.assertRaises(ValueError):
                state.conversion_rows(15,[["CardMove",0,bad,slot(1),71]])

    def fixture(self):
        t = Teller(SimpleNamespace(md={7:70,8:80},art={},stats={70:(33,1,1,3,400,500)}))
        t.me, t.field, t.facts, t.skip = 1,Field(0),{},2
        t.board = dict(counts=[[0]*18,[0]*18], cards=[])
        return t

    def test_public_departures_distinguish_copies_with_different_status(self):
        t = self.fixture()
        a,b,c = Card(70,wire.OPEN,arrival=1), Card(70,wire.OPEN,status=8,arrival=2), Card(80,wire.OPEN,arrival=3)
        t.field.pile(0,GRAVE).extend((a,b,c))
        t.board["counts"][0][GRAVE] = 1
        t.board["cards"] = [dict(player=0,locate=GRAVE,index=0,face_up=True,card_id=7)]
        lock = ["CardLockon",0,GRAVE | 2 << 8,0,0]
        last = PublicMove(["CardMove",0,slot(GRAVE,2),slot(DECK,up=False),8])
        first = PublicMove(["CardMove",0,slot(GRAVE,1),slot(DECK,up=False),7])
        t.rows = [lock,lock,last,first]
        with self.assertRaisesRegex(ValueError,"ambiguous"):
            t.repeated_targets(0,t.rows[:2])
        first.entry, last.entry = 2,3
        self.assertEqual(t.repeated_targets(0,t.rows[:2]),{0:b,1:c})
        self.assertIs(t.leaving(first[2],70,2), b)
        with self.assertRaises(ValueError):
            t.leaving(first[2],70,3)
        t.staying.add((0,GRAVE,70,2))
        with self.assertRaises(ValueError):
            t.leaving(first[2],70,2)

    def test_targets_survive_deferred_conversion_and_separate_flip_counting(self):
        state = Standing(Cards.load())
        rows = [["DuelStart", 0, 0, 0, 0], ["CardMove", 0, slot(0), slot(GRAVE), 7],
                ["CardFlipTurn", slot(BANISHED), 1, 0, 8],
                ["CardMove", 0, slot(1), slot(GRAVE, 1), 7],
                ["CardMove", 0, slot(2), slot(GRAVE, 2), 8]]
        lock = ["CardLockon", 0, GRAVE | 2 << 8, 0, 0]
        state.hear(dict(log_at=0,log=rows))
        next_q = dict(log_at=5, log=[lock,lock], pile_refs=[[5,3],[6,4]])
        state.hear(next_q)
        state.hear(next_q)
        state.hear(dict(log_at=7, log=[]))
        observed = [r for r in state.convert.log if r[0] == "CardLockon"]
        self.assertEqual([r.target_entry for r in observed], [2,3])
        self.assertFalse(hasattr(lock, "target_entry"))
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            state.hear(dict(next_q, pile_refs=[[5,1]]))
        with self.assertRaisesRegex(ValueError, "backwards"):
            state.hear(dict(log_at=5, log=[lock], pile_refs=[[5,3]]))
        for changed in (dict(pile_refs=[]), dict(pile_refs=[[5,3],[5,3],[6,4]]),
                        dict(log=[["CardLockon", 1, GRAVE, 0, 0], lock])):
            with self.assertRaisesRegex(ValueError, "inconsistent"):
                state.hear(dict(next_q, **changed))
        state.hear(next_q)
        self.assertEqual(state.heard, 7)
        self.assertEqual(sum(r[0]=="CardLockon" for r in state.convert.log), 2)

    def test_failed_reference_does_not_change_history_or_a_later_retransmission(self):
        state = Standing(Cards.load())
        for invalid in (-1, True, 0.0):
            with self.assertRaisesRegex(ValueError, "offset"):
                state.hear(dict(log_at=invalid, log=[]))
            self.assertIsNotNone(state.arrivals)
        rows = [["DuelStart", 0, 0, 0, 0], ["CardMove", 0, slot(0), slot(GRAVE), 7],
                ["CardLockon", 0, GRAVE, 0, 0]]
        with self.assertRaisesRegex(ValueError, "origin"):
            state.hear(dict(log=rows, log_at=0, pile_refs=[[2,99]]))
        self.assertIsNone(state.heard)
        self.assertEqual(state.arrivals.count, 0)
        self.assertFalse(state.public_log)
        state.hear(dict(log=rows, log_at=0, pile_refs=[[2,1]]))
        self.assertEqual(state.arrivals.visible, {1:(0,GRAVE,7)})

    def test_departure_and_target_history_must_use_the_same_object(self):
        state = Standing(Cards.load())
        rows = [["DuelStart", 0, 0, 0, 0], ["CardMove", 0, slot(0), slot(GRAVE), 7],
                ["CardMove", 0, slot(1), slot(GRAVE,1), 7], ["CardMove", 0, slot(GRAVE,1), slot(2), 7]]
        state.moved(dict(log_at=3, entry=2))
        with self.assertRaisesRegex(ValueError, "inconsistent public departure"):
            state.hear(dict(log_at=0,log=rows,pile_refs=[[3,1]]))
        self.assertEqual(state.departures, {3:2})
        state.hear(dict(log_at=0,log=rows,pile_refs=[[3,2]]))
        self.assertEqual(state.arrivals.visible, {1:(0,GRAVE,7)})

    def test_direct_lock_before_any_departure_disambiguates_summon_history(self):
        t = self.fixture()
        a,b,c = Card(70,wire.OPEN,arrival=1), Card(70,wire.OPEN,status=8,arrival=2), Card(80,wire.OPEN,arrival=3)
        t.field.pile(0,GRAVE).extend((a,b,c))
        t.board["counts"][0][GRAVE] = 3
        t.board["cards"] = [dict(player=0,locate=GRAVE,index=i,face_up=True,card_id=m)
                            for i,m in enumerate((7,8,7))]
        t.rows = [PublicMove(["CardLockon",0,GRAVE | 2 << 8,0,0]) for _ in range(2)]
        with self.assertRaisesRegex(ValueError,"ambiguous"):
            t.repeated_targets(0,t.rows)
        t.rows[0].target_entry, t.rows[1].target_entry = 3,1
        self.assertEqual(t.repeated_targets(0,t.rows), {0:c,1:a})
        t.facts["pile_names"] = [[0, GRAVE, 2, 7, 9, 2]]
        with self.assertRaisesRegex(ValueError, "conflicting"):
            t.repeated_targets(0,t.rows)

    def test_only_equivalent_unknowns_can_supply_a_newly_revealed_card(self):
        t = self.fixture()
        a,b,seen = Card(),Card(),Card(70,wire.OPEN,arrival=1)
        t.field.pile(0,BANISHED).extend((a,b,seen))
        t.board["counts"][0][BANISHED] = 2
        t.board["cards"] = [dict(player=0,locate=BANISHED,index=i,face_up=i==1,card_id=7*i) for i in range(2)]
        t.rows = []
        address = slot(BANISHED,2,False)
        self.assertIs(t.leaving(address,70),a)
        self.assertEqual([a.code,b.code],[0,0])
        b.status = 8
        with self.assertRaises(ValueError):
            t.leaving(address,70)

    def test_the_last_hidden_cell_is_not_necessarily_the_original_cell(self):
        t = self.fixture()
        a,b,seen = Card(),Card(),Card(70,wire.OPEN,arrival=1)
        t.field.pile(0,BANISHED).extend((a,seen,b))
        t.board["counts"][0][BANISHED] = 2
        t.board["cards"] = [dict(player=0,locate=BANISHED,index=i,face_up=i==0,card_id=7*(1-i)) for i in range(2)]
        t.rows = []
        address = slot(BANISHED,2,False)
        self.assertIs(t.leaving(address,70),a)
        b.status = 8
        with self.assertRaises(ValueError):
            t.leaving(address,70)
        b.status = 0
        b.code = 70
        with self.assertRaises(ValueError):
            t.leaving(address,70)
        b.code = 0
        t.board["cards"][0]["card_id"] = 99
        with self.assertRaises(ValueError):
            t.leaving(address,70)

    def test_old_snapshot_order_is_available_until_move_commits(self):
        t = self.fixture()
        a,b,seen = Card(),Card(),Card(70,wire.OPEN,arrival=1)
        pile = t.field.pile(0,BANISHED)
        pile.extend((a,b,seen))
        t.last_piles[0,wire.REMOVED] = [seen,a,b]
        t.board["counts"][0][BANISHED] = 2
        t.board["cards"] = [dict(player=0,locate=BANISHED,index=i,face_up=i==0,card_id=7*(1-i)) for i in range(2)]
        t.out, t.me, t.skip = [],1,1
        row = ["CardMove",0,slot(BANISHED,2,False),slot(GRAVE),7]
        t.rows = [row]
        t.CardMove(0,*row[1:])
        self.assertEqual(pile,[b,seen])
        self.assertEqual(t.last_piles,{})

    def test_resolution_can_return_the_source_before_both_marked_targets(self):
        for order in ((3, 1, 2), (2, 1, 3), (1, 2, 3)):
            t = self.fixture()
            a,b,c = Card(70,wire.OPEN,arrival=1), Card(70,wire.OPEN,status=8,arrival=2), Card(80,wire.OPEN,arrival=3)
            t.field.pile(0,GRAVE).extend((a,b,c))
            locks = [PublicMove(["CardLockon",0,GRAVE | 2 << 8,0,0]) for _ in range(2)]
            locks[0].target_entry, locks[1].target_entry = 1,2
            t.rows = locks + [["ChainSet",0,GRAVE,1,8],["ChainRun",0,GRAVE,1,8],["ChainStep",0,GRAVE,0,8]]
            for i, entry in enumerate(order):
                move = PublicMove(["CardMove",0,slot(GRAVE,2-i),slot(DECK,up=False),8 if entry==3 else 7])
                move.entry = entry
                t.rows.append(move)
            self.assertEqual(t.repeated_targets(0,locks), {0:a,1:b})
            locks[0][4] = 8
            with self.assertRaisesRegex(ValueError,"inconsistent"):
                t.repeated_targets(0,locks)

    def test_departure_cannot_consume_a_surviving_target_of_the_same_link(self):
        locks = [PublicMove(["CardLockon",0,GRAVE | 2 << 8,0,0]) for _ in range(3)]
        locks[0].target_entry, locks[1].target_entry, locks[2].target_entry = 1,2,1
        exit_row = PublicMove(["CardMove", 0, slot(GRAVE,2), slot(DECK,up=False), 7])
        exit_row.entry = 2
        rows = [*locks[:2], ["ChainSet",0,1,1,8], exit_row, ["CardMove",0,slot(0),slot(GRAVE,2),8],
                locks[-1], ["ChainSet",0,2,2,8]]
        shown, chain = target_links(rows,[dict(number=n,targets=[[0,GRAVE,2]]) for n in (1,2)])
        final, departed = {}, {}
        aims(rows, {(0,GRAVE):[8,8,7]}, (), shown=shown, chain=chain, final_slots=final, departures=departed)
        self.assertEqual(departed, {1:2})
        self.assertEqual(final, {0:(0,GRAVE,2),5:(0,GRAVE,2)})
