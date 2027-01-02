"""Public pile labels survive a promotion and end with the exposed stay."""
from types import SimpleNamespace
import pickle
import unittest
from unittest.mock import patch

from duelframe.live.player import Frames
from duelframe.room.verify import Observations
from duelframe.shadow.engine import GRAVE, BANISHED, DECK, EXTRA, HAND, Public, Seat
from duelframe.shadow.piles import Arrivals, align_revival, current, revival_command, selection
from duelframe.shadow.rules import Rules
from duelframe.shadow.mend import Mend


def slot(z, up=True):
    return (z << 1) | (int(up) << 14)


class Game:
    def __init__(self):
        self.face = True

    def __call__(self, op, *args):
        if op == "DuelGetCardNum":
            return getattr(self,"count",3)
        if op == "DuelGetCardFace":
            return int(self.face)
        if op == "DuelGetCardUniqueID":
            return self.flipped
        if op == "DuelGetCurrentPhase":
            return 2
        raise AssertionError(op)

    def card(self, uid):
        return 101


class PublicPiles(unittest.TestCase):
    def setUp(self):
        self.game = Game()
        self.state = SimpleNamespace(told=[], locked=[])
        self.seat = Seat(self.game, self.state, 1, "test")

    def lock(self, uid, zone):
        self.state.locked.append(dict(slot=(0, zone, 0), uid=uid))
        self.seat.event("CardLockon", 0, zone, 0, None)

    def test_public_callbacks_use_only_arrival_numbers(self):
        s = self.seat
        s.event("CardMove", 400, slot(0), slot(GRAVE), None)
        self.lock(400, GRAVE)
        s.event("CardHappen", slot(GRAVE), 101, 11 << 16 | 400, None)
        s.event("CardMove", 400, slot(GRAVE), slot(BANISHED), None)
        self.lock(400, BANISHED)
        s.event("CardMove", 400, slot(BANISHED), slot(DECK, False), None)
        self.lock(400, BANISHED)
        self.assertEqual(s.pile_refs, [[1, 1], [2, 1], [3, 1], [4, 2], [5, 2]])
        book = Arrivals()
        book.read(0, s.log[:4], s.pile_refs[:3])
        book.read(4, s.log[4:], s.pile_refs[3:])
        self.assertEqual(book.by_row[4], (2, 0, BANISHED, 101))
        self.assertFalse(book.visible)
        self.assertFalse(any(400 in r for r in s.log))

    def test_hidden_and_wrong_zone_targets_supply_no_reference(self):
        s = self.seat
        for zone in (DECK, BANISHED):
            s.event("CardMove", 502, slot(DECK, False), slot(zone, False), None)
            self.lock(502, zone)
        s.event("CardMove", 601, slot(0), slot(BANISHED), None)
        self.lock(601, GRAVE)
        self.game.face = False
        self.lock(601, BANISHED)
        self.assertFalse(s.pile_refs)

    def test_stale_slot_cannot_supply_a_target_or_flip_handle(self):
        self.game.count = 1
        public = Public(self.game)
        seat = Seat(self.game,public,1,"test")
        for zone in (GRAVE,BANISHED,EXTRA):
            public.event("CardLockon",0,256|zone,0)
            self.assertEqual(public.locked[-1]["uid"],0)
        seat.note("CardFlipTurn",slot(BANISHED)+64,1,0)
        self.assertEqual(seat.log[-1][-1],0)
        self.assertFalse(seat.stays)

    def test_turning_one_card_down_preserves_the_other_stay(self):
        s = self.seat
        s.event("CardMove", 81, slot(0), slot(BANISHED), None)
        s.event("CardMove", 82, slot(1), slot(BANISHED) + 64, None)
        self.game.flipped = 81
        s.event("CardFlipTurn", slot(BANISHED, False), 0, 0, None)
        self.assertEqual(s.log[-1][-1], 0)
        self.assertEqual(s.pile_entry, {82: 2})
        self.lock(82, BANISHED)
        self.assertEqual(s.pile_refs, [[2, 1], [3, 2]])
        observed = Arrivals()
        observed.read(0, s.log, s.pile_refs)
        self.assertEqual(observed.visible, {2: (0, BANISHED, 101)})
        self.assertFalse(current(SimpleNamespace(arrivals=observed), 2))
        with self.assertRaisesRegex(ValueError, "origin"):
            observed.read(4, [s.log[-1]], [[4, 1]])

    def test_fresh_flip_and_departure_do_not_expire_another_copy(self):
        for exit_row in (["CardFlipTurn", slot(BANISHED, False), 0, 0, 0],
                         ["CardMove", 0, slot(BANISHED), slot(DECK, False), 101]):
            rows = [["CardMove", 0, slot(0), slot(BANISHED), 101],
                    ["CardMove", 0, slot(1), slot(BANISHED)+64, 101],
                    ["CardFlipTurn", slot(BANISHED, False), 0, 0, 0],
                    ["CardFlipTurn", slot(BANISHED), 1, 0, 101], exit_row,
                    ["CardLockon", 0, BANISHED, 0, 0]]
            book = Arrivals()
            book.read(0, rows, [[2, 1], [4, 3], [5, 2]])
            self.assertEqual(book.visible, {2: (0, BANISHED, 101)})

    def test_multiple_reveals_shift_with_public_departures_and_promotions(self):
        out, hidden = slot(BANISHED), slot(BANISHED, False)
        rows = [["CardMove", 0, slot(0), out, 101],
                ["CardMove", 0, slot(DECK, False), hidden+64, 0],
                ["CardMove", 0, slot(DECK, False), hidden+128, 0],
                ["CardMove", 0, slot(1), out+192, 101],
                ["CardFlipTurn", out+64, 1, 0, 101],
                ["CardFlipTurn", out+128, 1, 0, 102],
                ["CardLockon", 0, 3 << 8 | BANISHED, 0, 0],
                ["CardMove", 0, out+192, slot(DECK, False), 101],
                ["CardFlipTurn", hidden, 0, 0, 0],
                ["CardLockon", 0, 2 << 8 | BANISHED, 0, 0]]
        book = Arrivals()
        book.read(0, rows, [[6, 1], [7, 1], [8, 3], [9, 2]])
        self.assertEqual(book.visible, {2: (0, BANISHED, 101), 4: (0, BANISHED, 102)})

    def test_two_identical_reveals_have_fresh_independent_public_anchors(self):
        s = self.seat
        for i in range(2):
            s.event("CardMove", 700+i, slot(DECK, False), slot(BANISHED, False)+64*i, None)
        s.event("CardMove", 880, slot(0), slot(BANISHED)+128, None)
        for i in range(2):
            self.game.flipped = 700+i
            s.event("CardFlipTurn", slot(BANISHED)+64*i, 1, 0, None)
        s.event("CardMove", 701, slot(BANISHED)+128, slot(DECK, False), None)
        self.lock(880, BANISHED)
        self.assertEqual(s.pile_refs, [[5, 3], [6, 1]])
        self.assertEqual(s.pile_entry, {880: 1})
        book = Arrivals()
        book.read(0, s.log, s.pile_refs)
        self.assertEqual(book.visible, {1: (0, BANISHED, 101), 2: (0, BANISHED, 101)})

    def test_invalid_or_reused_references_are_rejected(self):
        rows = [["CardMove", 0, slot(0), slot(GRAVE), 101], ["CardLockon", 0, GRAVE, 0, 0],
                ["CardMove", 0, slot(GRAVE), slot(DECK, False), 101], ["CardLockon", 0, GRAVE, 0, 0]]
        for refs in ([[1, 1], [1, 1]], [[1, True]], [[1.0, 1]], [[1, 2]], [[0, 1]], [[4, 1]], [[3, 1]],
                     [[2, 1], [3, 1]], [[1, 1, 8]], [[1, 0]], [[2, 1], [1, 1]]):
            with self.subTest(refs=refs), self.assertRaises(ValueError):
                Arrivals().read(0, rows, refs)
        for row in (["CardLockon", 1, GRAVE, 0, 0], ["CardLockon", 0, GRAVE, 2, 101],
                    ["CardMove", 0, slot(GRAVE), slot(1), 102], ["CardHappen", slot(BANISHED, False), 101, 0, 101]):
            with self.subTest(row=row), self.assertRaises(ValueError):
                Arrivals().read(0, [rows[0], row], [[1, 1]])
        with self.assertRaisesRegex(ValueError, "origin"):
            Arrivals().read(0, [rows[0], rows[2], rows[0], rows[3]], [[3, 1]])
        with self.assertRaisesRegex(ValueError, "origin"):
            Arrivals().read(0, [["CardMove", 0, slot(0), slot(BANISHED), 101],
                                ["CardFlipTurn", slot(BANISHED, False), 0, 0, 0],
                                ["CardLockon", 0, BANISHED, 0, 0]], [[2, 1]])

    def test_saved_state_exchanges_the_entire_visible_stay(self):
        seat = dict(pile_entry={40: 19, 80: 10}, pile_prints={40: (0, GRAVE, 101), 80: (0, GRAVE, 101)})
        valid = dict(slot=(0, GRAVE, 0), uid=40)
        stale = dict(slot=(0, GRAVE, 0), uid=56)
        active = dict(uid=40, player=0, zone=16, effect=11, card=101)
        public = dict(locked=[valid], chain=[dict(uid=80, targets=[valid, stale])], activating=active,
                      happened=[dict(active, turn=1), dict(active, uid=56, effect=22, turn=1), dict(active, turn=2)])
        point = SimpleNamespace(came=[40, 0, 40, 80], here={}, low=[], mind=pickle.dumps([public, seat]))
        actor = Mend()
        actor.cross = lambda *args: None
        actor.exchange_history(point, 40, 56, 1)
        public, restored = pickle.loads(point.mind)
        self.assertEqual(restored["pile_entry"], {56: 19, 80: 10})
        self.assertEqual(public["locked"][0]["uid"], 56)
        self.assertEqual(public["activating"]["uid"], 56)
        self.assertEqual([h["uid"] for h in public["happened"]], [40, 56, 56])
        self.assertEqual(next(h["effect"] for h in reversed(public["happened"]) if h["uid"] == 56), 11)
        self.assertEqual([t["uid"] for t in public["chain"][0]["targets"]], [56, 40])
        self.assertEqual(restored["pile_prints"], {56: (0, GRAVE, 101), 80: (0, GRAVE, 101)})
        self.assertEqual(point.came, [40, 0, 56, 80])
        actor.exchange_history(point, 56, 80, 1)
        self.assertEqual(pickle.loads(point.mind)[1]["pile_entry"], {80: 19, 56: 10})

    def test_chain_source_is_fixed_even_when_a_new_hand_binding_moves_a_target(self):
        public = Public(self.game)
        public.event("ChainSet",0,4,40<<16|1)
        public.locked = [dict(slot=(0,4,0),uid=40)]
        public.event("ChainSet",0,8,56<<16|2)
        saved = {k:v for k,v in vars(public).items() if k!="e"}
        point = SimpleNamespace(came=[40,56,0,40,56,56,40],here={},low=[],mind=pickle.dumps([saved,{}]))
        actor = Mend()
        actor.want = [["ChainSet",0,4,1,101],["ChainSet",0,8,2,101],["HandShuffle",0,0,0,0],
                      ["CardMove",0,26,16416,101],["ChainRun",0,8,2,101],["ChainEnd",0,8,2,101],
                      ["ChainRun",0,4,1,101]]
        actor.cross = lambda *args:False
        actor.exchange_history(point,40,56,3)
        vars(public).update(pickle.loads(point.mind)[0])
        self.assertEqual(point.came,[40,56,0,56,56,56,40])
        self.assertEqual([x["uid"] for x in public.chain],[40,56])
        self.assertEqual(public.chain[1]["targets"][0]["uid"],56)
        public.event("ChainEnd",0,8,56<<16|2)
        public.event("ChainRun",0,4,40<<16|1)
        public.event("CardDisable",0,18,56)
        self.assertEqual(public.told,[])
        public.event("CardDisable",0,18,40)
        self.assertEqual(public.told,[["CardDisable",0,0,1,101]])
        public.event("ChainEnd",0,4,40<<16|1)
        public.event("CardDisable",0,18,40)
        self.assertEqual(public.told,[])

    def test_only_new_links_follow_rebound_activations(self):
        actor = Mend()
        actor.want = [["ChainSet",0,4,1,101],["HandShuffle",0,0,0,0],
                      ["ChainSet",0,9,2,101],["ChainRun",0,9,2,101],
                      ["ChainEnd",0,9,2,101],["ChainRun",0,4,1,101]]
        actor.cross = lambda *args:False
        def saved(uids):
            chain = [dict(number=i,uid=u,targets=[]) for i,u in enumerate(uids,1)]
            return pickle.dumps([dict(chain=chain),{}])
        point = SimpleNamespace(came=[40,0,56,56,56,40],here={},low=[],mind=saved([40,56]))
        actor.exchange_history(point,40,56,2)
        self.assertEqual(point.came,[40,0,40,40,40,40])
        self.assertEqual([l["uid"] for l in pickle.loads(point.mind)[0]["chain"]],[40,40])
        actor.want.extend([["ChainEnd",0,4,1,101],["ChainSet",0,4,1,101],["ChainRun",0,4,1,101]])
        point = SimpleNamespace(came=[40,0,56,56,56,40,40,40,40],here={},low=[],mind=saved([40]))
        actor.exchange_history(point,40,56,2)
        self.assertEqual(point.came[-3:],[40,56,56])
        self.assertEqual(pickle.loads(point.mind)[0]["chain"][0]["uid"],56)

    def test_late_identity_exchange_updates_both_ends_of_live_equips(self):
        # No pile entry is active for any of these objects.
        public = dict(equips={20:4,10:4,111:55},locked=[dict(uid=4)],
                      shown={DECK:({32:0},{}),EXTRA:({56:1},{77:2})})
        seat = dict(visible={4:dict(locate=2),20:dict(locate=9)},met={4,20},face_types={4:123})
        seat.update(resolved_field=(2,4,0,2,1,77,4,123),commanded=20,placed=(4,9),
                    coin_source=(2,4,0,2,1,77,20,88),awaiting_coin=(3,20,0,3,2,88,4,77))
        point = SimpleNamespace(came=[4,20,10,4],here={},low=[],mind=pickle.dumps([public,seat]))
        actor = Mend()
        actor.cross = lambda *args:False
        actor.exchange_history(point,4,32,1)
        actor.exchange_history(point,20,28,1)
        actor.exchange_history(point,28,56,1)
        observed,view = pickle.loads(point.mind)
        self.assertEqual(observed["equips"],{56:32,10:32,111:55})
        self.assertEqual(observed["locked"][0]["uid"],32)
        self.assertEqual(view["met"],{32,56})
        self.assertEqual(view["visible"],{32:dict(locate=2),56:dict(locate=9)})
        self.assertEqual(view["face_types"],{32:123})
        self.assertEqual(observed["shown"],{DECK:({4:0},{}),EXTRA:({28:1},{77:2})})
        self.assertEqual(view["resolved_field"],(2,32,0,2,1,77,4,123))
        self.assertEqual(view["coin_source"],(2,32,0,2,1,77,56,88))
        self.assertEqual(view["awaiting_coin"],(3,56,0,3,2,88,32,77))
        self.assertEqual((view["commanded"],view["placed"]),(56,(32,9)))
        self.assertEqual(point.came,[4,56,10,32])
        actor.exchange_history(point,56,10,1)
        self.assertEqual(list(pickle.loads(point.mind)[0]["equips"].items()),[(10,32),(56,32),(111,55)])
        # Swapping whole field records does not change object identity.
        actor.cross = lambda *args:True
        before = point.mind
        actor.exchange_history(point,32,4,1,whole=True)
        self.assertEqual(point.mind,before)
        actor.cross = lambda *args:False
        actor.exchange_history(point,32,4,1,whole=True)
        self.assertEqual(pickle.loads(point.mind)[1]["resolved_field"][1],4)

    def test_a_pending_field_read_can_outlast_its_equipment(self):
        seat = dict(resolved_field=(2,4,0,2,1,77,4,123),face_types={4:123},visible={4:dict(locate=2)})
        point = SimpleNamespace(came=[],here={},low=[],mind=pickle.dumps([{},seat]))
        actor = Mend()
        actor.cross = lambda *args: False
        actor.exchange_history(point,4,32,1)
        updated = pickle.loads(point.mind)[1]
        self.assertEqual(updated["resolved_field"][1],32)
        self.assertEqual(updated["face_types"],{32:123})
        self.assertEqual(updated["visible"],{32:dict(locate=2)})

    def test_revealed_again_stay_moves_with_a_snapshot_and_keeps_both_counts(self):
        s = self.seat
        s.event("CardMove", 88, slot(0), slot(BANISHED), None)
        self.game.flipped = 88
        s.event("CardFlipTurn", slot(BANISHED, False), 0, 0, None)
        s.event("CardFlipTurn", slot(BANISHED), 1, 0, None)
        self.assertFalse(s.pile_entry)
        self.assertEqual(s.stays[88], (2, 0, BANISHED, 101))
        state = {k: v for k, v in vars(s).items() if k not in ("e", "public")}
        point = SimpleNamespace(came=[88], here={}, low=[], mind=pickle.dumps([{}, state]))
        actor = Mend()
        actor.cross = lambda *args: None
        actor.exchange_history(point, 88, 96, 0)
        vars(s).update(pickle.loads(point.mind)[1])
        self.assertEqual(s.stays, {96: (2, 0, BANISHED, 101)})
        s.event("CardMove", 96, slot(BANISHED), slot(GRAVE), None)
        self.assertEqual(s.pile_refs, [[1, 1], [3, 2]])
        self.assertEqual((s.pile_entry[96], s.stays[96][0]), (2, 3))
        observed = Arrivals()
        observed.read(0, s.log, s.pile_refs)
        self.assertEqual(observed.visible, {3: (0, GRAVE, 101)})

    def test_first_and_second_group_are_bound_to_their_own_visible_stays(self):
        s = self.seat
        for u in (80, 90, 100, 110):
            s.event("CardMove", u, slot(0), slot(GRAVE), None)
        for u in (90, 80, 110, 100):
            self.lock(u, GRAVE)
        observation = Arrivals()
        observation.read(0, s.log, s.pile_refs)
        actor = SimpleNamespace(arrivals=observation, seat=s, cursor=4, next=0, asked=[dict(end=8)],
                                want=s.log, pile=lambda p,z: [80, 90, 100, 110], card=self.game.card)
        first = [(101, 80, GRAVE), (101, 90, GRAVE)]
        other = [(101, 100, GRAVE), (101, 110, GRAVE)]
        self.assertEqual(selection(actor, first, 1, 3, True, []), [1, 0])
        for conflict in ((102, 80, GRAVE), (101, 80, BANISHED)):
            self.assertIsNone(selection(actor, [conflict, first[1]], 1, 3, True, []))
        self.assertIsNone(selection(actor, first, 3, 4, True, []))
        self.assertIsNone(selection(actor, first, 2, 2, True, [80]))
        self.assertIsNone(selection(actor, first * 2, 1, 1, False, []))
        actor.cursor = 6
        self.assertEqual(selection(actor, other, 2, 2, True, []), [1, 0])
        self.assertEqual(selection(actor, other, 1, 1, False, []), [1])
        s.stays[100] = s.stays[110]
        self.assertIsNone(current(actor, 6))

    def test_revival_uses_the_instance_before_the_placement_and_one_verified_slot(self):
        labels = {10:(1,0,GRAVE,101), 20:(2,0,GRAVE,101), 30:(3,0,GRAVE,102)}
        target = slot(3)
        rows = [["CardMove", 3 << 16, slot(GRAVE), target, 101], ["RunSpSummon",target,0,0,101]]
        changes = []
        actor = SimpleNamespace(arrivals=SimpleNamespace(by_row={0:labels[20]}),
                                seat=SimpleNamespace(stays=labels), cursor=0, next=0, asked=[dict(end=2)],
                                e=SimpleNamespace(basic=lambda p,z,i:[101]),
                                public=SimpleNamespace(activating=None, locked=[], chain=[]),
                                him=0, waiting=("WaitInput",7,20,-1,0), want=rows, pile=lambda p,z:[10,20,30],
                                card=lambda u:labels[u][-1],exchange=lambda *args:changes.append(args))
        menu = [(101,10,GRAVE), (101,20,GRAVE)]
        self.assertEqual(selection(actor,menu,1,1,False,[]), [1])
        self.assertIsNone(selection(actor,menu[:1],1,1,False,[]))
        self.assertIsNone(selection(actor,menu+menu,1,1,False,[]))
        calls = [("DuelComDoCommand",0,3,0,12)]
        self.assertTrue(align_revival(actor,calls))
        actor.e.basic = lambda p,z,i:[101+i]
        self.assertFalse(align_revival(actor,calls))
        actor.e.basic = lambda p,z,i:[101]
        actor.public.chain = [dict(uid=30, targets=[dict(slot=(0,GRAVE,0), uid=10)])]
        self.assertFalse(align_revival(actor,calls))
        actor.public.chain = []
        actor.public.locked = [dict(slot=(0,GRAVE,0), uid=20)]
        self.assertFalse(align_revival(actor,calls))
        actor.public.locked = []
        self.assertFalse(align_revival(actor,[("DuelComDoCommand",0,4,0,12)]))
        actor.waiting = ("WaitInput",7,10,-1,0)
        self.assertFalse(align_revival(actor,calls))
        actor.waiting = ("WaitInput",7,20,-1,0)
        rows[0][2] += 128
        self.assertFalse(align_revival(actor,calls))
        rows[0][2] += 64
        self.assertIsNone(selection(actor,menu,1,1,False,[]))
        self.assertEqual(changes,[(0,GRAVE,1,0)])

    def test_cost_list_does_not_select_its_automatically_paid_source(self):
        labels = {10:(1,0,GRAVE,101),20:(2,0,GRAVE,102),30:(3,0,GRAVE,101)}
        top = slot(GRAVE)+128
        rows = [["CardHappen",top,101,11 << 16,101],
                ["CardMove",1 << 24,top,slot(BANISHED),101],
                ["CardMove",1 << 24,top-64,slot(BANISHED)+64,102],
                ["ChainSet",0,GRAVE,1,101]]
        actor = SimpleNamespace(arrivals=SimpleNamespace(by_row={0:labels[30],1:labels[30],2:labels[20]}),
                                seat=SimpleNamespace(stays=labels), cursor=1,next=0,asked=[dict(end=4)],
                                him=0,want=rows,pile=lambda p,z:[10,20,30] if z==GRAVE else [],card=lambda u:labels[u][-1],
                                public=SimpleNamespace(activating=dict(uid=30,player=0,zone=GRAVE,card=101,effect=11),chain=[]))
        menu = [(101,10,GRAVE), (102,20,GRAVE)]
        self.assertEqual(selection(actor,menu,1,1,True,[]), [1])
        self.assertIsNone(selection(actor,menu+[(101,30,GRAVE)],1,1,True,[]))
        for key in ("player","zone","card","effect","uid"):
            actor.public.activating[key] ^= 1
            self.assertIsNone(selection(actor,menu,1,1,True,[]))
            actor.public.activating[key] ^= 1
        rows[1][3] += 5*64
        rows[2][3] += 5*64
        self.assertIsNone(selection(actor,menu,1,1,True,[]))
        rows[1][3] -= 5*64
        rows[2][3] -= 5*64
        for i, col in ((0,2),(1,2),(2,1),(2,2),(2,3),(2,4),(3,3),(3,4)):
            rows[i][col] ^= 1
            self.assertIsNone(selection(actor,menu,1,1,True,[]))
            rows[i][col] ^= 1
        actor.asked[0]["end"] = 3
        self.assertIsNone(selection(actor,menu,1,1,True,[]))

        rows.insert(3,["RunDialog",0,4,1 << 16 | 102,0])
        actor.asked[0]["end"] = 5
        self.assertEqual(selection(actor,menu,1,1,True,[]),[1])
        for col in (1,2,3,4):
            rows[3][col] ^= 1
            self.assertIsNone(selection(actor,menu,1,1,True,[]))
            rows[3][col] ^= 1
        actor.asked[0]["end"] = 4
        self.assertIsNone(selection(actor,menu,1,1,True,[]))

    @patch.dict("duelframe.shadow.piles.CARD_TYPES", {101:1})
    def test_single_highlighted_cost_is_enclosed_by_its_activation_and_shuffle(self):
        labels = {10:(1,0,GRAVE,101),20:(2,0,GRAVE,102),30:(3,0,GRAVE,101)}
        top = slot(GRAVE)+128
        rows = [["CardHappen",top,102,11 << 16,102],
                ["CardLockon",0,2 << 8 | GRAVE,1,0],
                ["CardMove",1 << 24,top,slot(DECK,False),101],
                ["DeckShuffle",0,0,0,0],["ChainSet",0,GRAVE,1,102]]
        actor = SimpleNamespace(arrivals=SimpleNamespace(by_row={0:labels[20],2:labels[10]}),
                                seat=SimpleNamespace(stays=labels), cursor=1,next=0,asked=[dict(end=5)],
                                him=0,want=rows,pile=lambda p,z:[10,20,30],card=lambda u:labels[u][-1],
                                public=SimpleNamespace(activating=dict(uid=20,player=0,zone=GRAVE,card=102,effect=11),chain=[]))
        menu = [(101,30,GRAVE),(101,10,GRAVE)]
        self.assertEqual(selection(actor,menu,1,1,True,[]),[1])
        for i,col in ((0,1),(0,2),(0,3),(1,1),(1,2),(2,1),(2,3),(2,4),(3,1),(4,3),(4,4)):
            rows[i][col] ^= 1 << 16 if (i,col) == (0,3) else 1
            self.assertIsNone(selection(actor,menu,1,1,True,[]))
            rows[i][col] ^= 1 << 16 if (i,col) == (0,3) else 1
        self.assertIsNone(selection(actor,menu,1,2,True,[]))
        actor.asked[0]["end"] = 4
        self.assertIsNone(selection(actor,menu,1,1,True,[]))

    def test_automatic_prompts_merge_once_and_never_change_the_earlier_question(self):
        frames = Frames(lambda v:v)
        first = dict(events=[], facts=dict(log_at=7, log=[["CardLockon", 0, GRAVE, 0, 0]], pile_refs=[[7, 2]]))
        frames.keep(first)
        second = dict(events=[], facts=dict(log_at=8, log=[["CardLockon", 0, GRAVE, 0, 0]], pile_refs=[[8, 3]]))
        self.assertEqual(frames.post(second)["facts"]["pile_refs"], [[7, 2], [8, 3]])
        self.assertEqual(second["facts"]["pile_refs"], [[8, 3]])
        self.assertNotIn("pile_refs", frames.post(dict(events=[], facts=dict(log_at=9, log=[])))["facts"])

    def test_public_multi_costs_leave_the_source_in_place(self):
        stays = {i:(i,0,GRAVE,100+i%2) for i in (10,11,12,13)}
        rows = [["CardHappen",slot(GRAVE)+192,101,12 << 16,101],
                ["CardMove",1 << 24,slot(GRAVE)+192,slot(BANISHED),100],
                ["CardMove",1 << 24,slot(GRAVE)+128,slot(BANISHED)+64,101],
                ["ChainSet",0,GRAVE,1,101]]
        s = SimpleNamespace(him=0,cursor=1,next=0,asked=[dict(end=4)],want=rows,
            seat=SimpleNamespace(stays=stays),waiting=("RunList",0,8,0,0),
            arrivals=SimpleNamespace(by_row={0:stays[13],1:stays[10],2:stays[11]}),
            pile=lambda p,z:[10,11,12,13] if z==GRAVE else [],card=lambda u:stays[u][-1],
            public=SimpleNamespace(resolving=None,chain=[],activating=dict(player=0,zone=GRAVE,card=101,effect=12,uid=13)))
        menu = [(100,12,GRAVE),(101,11,GRAVE),(100,10,GRAVE)]
        self.assertEqual(selection(s,menu,2,2,True,[]),[2,1])
        s.waiting = ("RunList",0,76,0,0)
        self.assertEqual(selection(s,menu,1,3,True,[]),[2,1])
        self.assertIsNone(selection(s,menu,3,3,True,[]))
        for i,j in ((0,1),(1,1),(1,2),(2,3),(2,4),(3,3)):
            rows[i][j] ^= 1
            self.assertIsNone(selection(s,menu,1,3,True,[]))
            rows[i][j] ^= 1
        s.arrivals.by_row[2] = stays[13]
        self.assertIsNone(selection(s,menu,1,3,True,[]))

    def test_end_phase_return_uses_one_arrival_before_the_turn_changes(self):
        rows = [["PhaseChange",0,5,0,0],["CardHappen",36,201,0,201],
                ["CardLockon",0,272,1,0],["CardMove",0,slot(GRAVE)+64,slot(DECK,False),101],
                ["DeckShuffle",0,0,0,0],["TurnChange",1,0,0,0],["PhaseChange",1,0,0,0]]
        stays = {u:(u,0,GRAVE,101) for u in (4,6)}
        counts = [[0]*18,[0]*18]
        counts[0][GRAVE],counts[0][DECK] = 1,21
        survivor = dict(player=0,locate=GRAVE,index=0,face_up=True,card_id=101)
        board = dict(my_player=1,turn_player=1,turn=3,phase=0,cards=[survivor],counts=counts)
        ask = ["WaitInput",1,0,-1]
        facts = dict(ask=ask,happened=[],chain=[],locked=[],resolving=None,activating=None,
                     pile_refs=[[3,4]],pile_names=[[0,GRAVE,0,101,102,16]])
        packet = dict(frame=dict(board=board,window="WaitInput",subtype=1),facts=facts)
        previous = SimpleNamespace(waiting=("RunDialog",2,1,8,0),cursor=2,next=0,n=1,
                                   ways=[[("DuelDlgSetResult",1)]])
        event = dict(turn=2,player=0,zone=18,card=201,effect=0,uid=8)
        s = SimpleNamespace(him=0,me=1,cursor=2,next=0,asked=[dict(end=7,ask=ask,said=[packet])],
                want=rows,seat=SimpleNamespace(stays=stays,pile_entry={6:16}),waiting=("RunList",0,7,0,0),
                arrivals=SimpleNamespace(by_row={3:stays[4]},movement={6:16}),arrival_board=Rules.arrival_board,
                stack=[previous],uids=[0,8],pile=lambda p,z:[4,6],card=lambda u:201 if u==8 else 101,
                e=lambda fn,*args:{"DuelGetCardNum":20,"DuelGetCurrentPhase":5,
                                   "DuelGetTurnNum":2,"DuelWhichTurnNow":0}[fn],
                public=SimpleNamespace(chain=[],activating=None,resolving=None,locked=[],
                                       said=dict(text=78,mix=[]),happened=[event]))
        menu = [(101,u,GRAVE) for u in (6,4)]
        with patch("duelframe.shadow.piles.CARD_TYPES",{101:1}):
            self.assertEqual(selection(s,menu,1,1,True,[]),[1])
            for i,j in ((0,2),(1,4),(2,2),(3,3),(4,1),(5,1),(6,2)):
                rows[i][j] ^= 1
                self.assertIsNone(selection(s,menu,1,1,True,[]),(i,j))
                rows[i][j] ^= 1
            for obj,key,val in ((facts,"pile_refs",[[3,6]]),(board,"turn",2),(board,"phase",5),
                                (event,"uid",6),(survivor,"face_up",False),(s.asked[0],"end",6)):
                with patch.dict(obj,{key:val}):
                    self.assertIsNone(selection(s,menu,1,1,True,[]))
            s.stack.insert(0,previous)
            self.assertIsNone(selection(s,menu,1,1,True,[]))
            s.stack[0] = SimpleNamespace(cursor=2,next=0,waiting=previous.waiting,n=1,
                                         ways=[[("DuelDlgSetResult",0)]])
            self.assertIsNone(selection(s,menu,1,1,True,[]))
            s.stack[0].cursor = 1
            self.assertEqual(selection(s,menu,1,1,True,[]),[1])
            previous.waiting = ("RunDialog",2,1,8,1)
            self.assertIsNone(selection(s,menu,1,1,True,[]))

    def test_interleaved_single_lists_before_a_draw_preserve_each_arrival(self):
        stays = {u:(u,0,GRAVE,101) for u in (4,6,8)}
        rows = [["ChainRun",0,GRAVE,1,150],["ChainStep",0,GRAVE,0,150],
                ["CardLockon",0,528,1,0],["CardMove",0,slot(GRAVE)+128,slot(DECK,False),101],
                ["CardLockon",0,272,1,0],["CardMove",0,slot(GRAVE)+64,slot(DECK,False),101],
                ["DeckShuffle",0,0,0,0],["CardMove",9<<16,slot(DECK,False),slot(HAND,False)+64,0],
                ["ChainEnd",0,GRAVE,1,150]]
        counts = [[0]*18,[0]*18]
        counts[0][GRAVE],counts[0][HAND],counts[0][DECK] = 1,2,21
        survivor = dict(player=0,locate=GRAVE,index=0,face_up=True,card_id=101)
        frame = dict(board=dict(cards=[survivor],my_player=1,counts=counts))
        facts = dict(chain=[],resolving=None,locked=[],activating=None,pile_refs=[[3,6],[5,4]],
                     pile_names=[[0,GRAVE,0,101,102,18]])
        s = SimpleNamespace(him=0,me=1,cursor=2,next=0,asked=[dict(end=9,said=[dict(frame=frame,facts=facts)])],
                want=rows,seat=SimpleNamespace(stays=stays,pile_entry={8:18}),waiting=("RunList",0,6,0,0),
                arrivals=SimpleNamespace(by_row={3:stays[6],5:stays[4]},movement={8:18}),
                arrival_board=Rules.arrival_board,e=lambda fn,p,z:{HAND:1,DECK:20}[z],
                pile=lambda p,z:[4,6,8],card=lambda u:101,
                public=SimpleNamespace(resolving=1,activating=None,locked=[],said=dict(text=78,mix=[]),
                                       chain=[dict(number=1,state=1,player=0,zone=GRAVE,card=150)]))
        menu = [(101,u,GRAVE) for u in (8,4,6)]
        with patch("duelframe.shadow.piles.CARD_TYPES",{101:1}):
            self.assertEqual(selection(s,menu,1,1,False,[]),[2])
            self.assertEqual(selection(s,menu[:2],1,1,False,[6]),[1])
            self.assertIsNone(selection(s,menu[:2],1,1,False,[8]))
            self.assertIsNone(selection(s,menu,1,1,False,[6]))
            for i,j in ((0,4),(1,2),(2,2),(3,3),(4,2),(5,4),(6,1),(7,3),(8,4)):
                rows[i][j] ^= 1
                self.assertIsNone(selection(s,menu,1,1,False,[]),(i,j))
                rows[i][j] ^= 1
            facts["pile_names"][0][-1] = 16
            self.assertIsNone(selection(s,menu,1,1,False,[]))
            facts["pile_names"][0][-1] = 18
            s.asked[0]["end"] = 8
            self.assertIsNone(selection(s,menu,1,1,False,[]))
            rows.append(["PhaseChange",0,5,0,0])
            s.asked[0]["end"] = len(rows)
            s.arrivals.raised = {2:stays[6],4:stays[4]}
            s.arrivals.entered = {}
            facts.update(log_at=0,log=rows[:],grave_marks=[[2,6],[4,4]])
            self.assertEqual(selection(s,menu,1,1,False,[]),[2])
            with patch.dict(facts,pile_names=[[0,GRAVE,0,101,102,16]]):
                self.assertIsNone(selection(s,menu,1,1,False,[]))
            rows.pop()
            # A later effect changed the pile before our next prompt.
            # Both the highlight and the exit must identify each copy.
            rows.extend([["CardHappen",slot(3),150,11<<16,150],
                         ["CardMove",1<<24,slot(GRAVE),slot(DECK,False),101]])
            s.asked[0]["end"] = len(rows)
            counts[0][GRAVE] = 0
            counts[0][DECK] = 22
            frame["board"]["cards"] = []
            facts.update(log_at=0,log=rows[:],grave_marks=[[2,6],[4,4]],pile_names=[])
            facts["pile_refs"].append([10,8])
            s.arrivals.by_row[10] = stays[8]
            self.assertEqual(selection(s,menu,1,1,False,[]),[2])
            self.assertEqual(selection(s,menu[:2],1,1,False,[6]),[1])
            with patch.dict(s.arrivals.by_row,{10:stays[4]}):
                self.assertIsNone(selection(s,menu,1,1,False,[]))
            for z in (HAND,DECK,GRAVE):
                counts[0][z] -= 1
                self.assertIsNone(selection(s,menu,1,1,False,[]))
                counts[0][z] += 1
            with patch.dict(s.arrivals.raised,{2:stays[8]}):
                self.assertIsNone(selection(s,menu,1,1,False,[]))
            for key,value in (("grave_marks",[[2,4],[4,6]]),("grave_marks",[[2,6]]),
                              ("pile_refs",[[3,4],[5,6]]),("log_at",1),("log",rows[:8]),("log",rows[:-1])):
                with patch.dict(facts,{key:value}):
                    self.assertIsNone(selection(s,menu,1,1,False,[]))

    def test_banished_tribute_preserves_the_highlighted_grave_instance(self):
        stays = {i:(i,0,GRAVE,100) for i in (10,12)}
        rows = [["ChainRun",0,9,1,150],["ChainStep",0,9,0,150],["CardLockon",0,272,1,0],
                ["CardMove",8<<16,slot(3),slot(BANISHED)+64,98],
                ["CardMove",3<<16,slot(GRAVE)+64,slot(3),100],
                ["RunSpSummon",slot(3),0,0,100],["CutinSuccess",0,0,5,100],["ChainEnd",0,9,1,150]]
        piles = {GRAVE:[10,12],BANISHED:[14],3:[20]}
        s = SimpleNamespace(him=0,cursor=2,next=0,asked=[dict(end=8)],want=rows,
            seat=SimpleNamespace(stays=stays),waiting=("RunList",0,39,0,0),uids=[0,0,10],
            arrivals=SimpleNamespace(by_row={4:stays[10]}),uid=lambda p,z,i:piles[z][i],e=lambda *args:1,
            pile=lambda p,z:piles[z],card=lambda u:98 if u==20 else 100,
            public=SimpleNamespace(resolving=1,activating=None,locked=[],said=dict(text=285,mix=[]),
                chain=[dict(number=1,state=1,player=0,zone=9,card=150)]))
        menu = [(100,12,GRAVE),(100,10,GRAVE)]
        self.assertEqual(selection(s,menu,1,1,False,[]),[1])
        for key,value in (("activating",dict(uid=21)),("locked",[dict(uid=14)]),
                          ("said",dict(text=285,mix=[[5,999]]))):
            with patch.object(s.public,key,value):
                self.assertIsNone(selection(s,menu,1,1,False,[]))
        rows[6][3] = 0
        self.assertIsNone(selection(s,menu,1,1,False,[]))
        rows[6][3] = 5
        s.waiting = ("WaitInput",8,48,0,0)
        self.assertEqual(revival_command(s,[(0,GRAVE,0),(0,GRAVE,1)]),(0,GRAVE,0))
        self.assertIsNone(revival_command(s,[(0,GRAVE,1)]))
        s.cursor,s.waiting,s.public.said = 3,("WaitInput",8,150,2,0),None
        self.assertIsNone(revival_command(s,[(0,3,0)]))
        piles[GRAVE].reverse()
        self.assertEqual(revival_command(s,[(0,3,0)]),(0,3,0))
        s.uids[2] = 12
        self.assertIsNone(revival_command(s,[(0,3,0)]))
        s.uids[2] = 10
        for invalid in ([20],[10],[14,16]):
            piles[BANISHED] = invalid
            self.assertIsNone(revival_command(s,[(0,3,0)]))

    def test_released_monster_and_revival_are_not_the_same_grave_stay(self):
        stays = {i:(i,0,GRAVE,100) for i in (10,12)}
        rows = [["ChainRun",0,9,1,150],["ChainStep",0,9,0,150],["CardLockon",0,272,1,0],
                ["CardMove",8 << 16,slot(3),slot(GRAVE)+128,98],
                ["CardMove",3 << 16,slot(GRAVE)+64,slot(3),100],
                ["RunSpSummon",slot(3),0,0,100],["CutinSuccess",0,0,5,100],["ChainEnd",0,9,1,150]]
        s = SimpleNamespace(him=0,cursor=2,next=0,asked=[dict(end=8)],want=rows,
            seat=SimpleNamespace(stays=stays),waiting=("RunList",0,39,0,0),
            arrivals=SimpleNamespace(by_row={4:stays[10]}),uid=lambda *args:20,e=lambda *args:1,
            pile=lambda p,z:[10,12],card=lambda u:98 if u==20 else 100,
            public=SimpleNamespace(resolving=1,said=dict(text=285),chain=[dict(number=1,state=1,player=0,zone=9,card=150)]))
        menu = [(100,12,GRAVE),(100,10,GRAVE)]
        self.assertEqual(selection(s,menu,1,1,False,[]),[1])
        s.public.chain.append(dict(number=2,state=1))
        self.assertIsNone(selection(s,menu,1,1,False,[]))
        s.public.chain.pop()
        s.public.resolving = 2
        self.assertIsNone(selection(s,menu,1,1,False,[]))
        s.public.resolving = 1
        for i,j in ((0,4),(1,2),(2,2),(3,3),(4,3),(5,4),(6,1),(7,3)):
            rows[i][j] ^= 1
            self.assertIsNone(selection(s,menu,1,1,False,[]))
            rows[i][j] ^= 1
        s.asked[0]["end"] = 7
        self.assertIsNone(selection(s,menu,1,1,False,[]))

    def test_tribute_from_hand_does_not_occupy_the_revival_zone(self):
        stays = {i:(i,0,GRAVE,100) for i in (10,12)}
        rows = [["ChainRun",0,9,1,150],["ChainStep",0,9,0,150],["CardLockon",0,272,1,0],
                ["CardMove",8 << 16,slot(HAND,False)+64,slot(GRAVE)+128,98],
                ["CardMove",3 << 16,slot(GRAVE)+64,slot(4),100],
                ["RunSpSummon",slot(4),0,0,100],["CutinSuccess",0,0,5,100],["ChainEnd",0,9,1,150]]
        state = {HAND:[18,20], GRAVE:[10,12]}
        s = SimpleNamespace(him=0,cursor=2,next=0,asked=[dict(end=8)],want=rows,
            seat=SimpleNamespace(stays=stays),waiting=("RunList",0,39,0,0),
            arrivals=SimpleNamespace(by_row={4:stays[10]}),uid=lambda p,z,i:state[z][i],
            e=lambda op,p,z:len(state.get(z,[])),pile=lambda p,z:state.get(z,[]),
            card=lambda u:98 if u==20 else 100,
            public=SimpleNamespace(resolving=1,said=dict(text=285),chain=[dict(number=1,state=1,player=0,zone=9,card=150)]))
        menu = [(100,12,GRAVE),(100,10,GRAVE)]
        self.assertEqual(selection(s,menu,1,1,False,[]),[1])
        self.assertEqual(selection(s,menu[::-1],1,1,False,[]),[0])
        for field,wrong in ((1,0),(2,slot(HAND,False)),(2,slot(HAND,False)+128),
                            (2,slot(HAND)+64),(3,slot(GRAVE)),(4,0),(4,100)):
            saved, rows[3][field] = rows[3][field], wrong
            self.assertIsNone(selection(s,menu,1,1,False,[]))
            rows[3][field] = saved
        state[4] = [28]
        self.assertIsNone(selection(s,menu,1,1,False,[]))
        del state[4]
        rows[3][4] = 100
        s.card = lambda uid:100
        self.assertEqual(selection(s,menu,1,1,False,[]),[1])
        self.assertIsNone(selection(s,[(100,12,GRAVE),(100,20,HAND)],1,1,False,[]))
        s.arrivals.by_row.clear()
        self.assertIsNone(selection(s,menu,1,1,False,[]))

    def test_revival_after_several_tributes_requires_a_vacated_or_empty_zone(self):
        stays = {i:(i,0,GRAVE,100) for i in (10,12)}
        rows = [["ChainRun",0,9,1,150],["ChainStep",0,9,0,150],["CardLockon",0,272,1,0],
                ["CardMove",8<<16,slot(2),slot(GRAVE)+128,100],
                ["CardMove",8<<16,slot(3),slot(GRAVE)+192,101],
                ["CardMove",3<<16,slot(GRAVE)+64,slot(4),100],
                ["RunSpSummon",slot(4),0,0,100],["CutinSuccess",0,0,5,100],["ChainEnd",0,9,1,150]]
        zones = {2:20,3:22}
        s = SimpleNamespace(him=0,cursor=2,next=0,asked=[dict(end=9)],want=rows,
            seat=SimpleNamespace(stays=stays),waiting=("RunList",0,39,0,0),
            arrivals=SimpleNamespace(by_row={5:stays[10]}),uid=lambda p,z,i:zones.get(z,0),
            e=lambda op,p,z,*args:int(z in zones),pile=lambda p,z:[10,12] if z==GRAVE else [],
            card=lambda u:101 if u==22 else 100,
            public=SimpleNamespace(resolving=1,said=dict(text=285),chain=[dict(number=1,state=1,player=0,zone=9,card=150)]))
        menu = [(100,12,GRAVE),(100,10,GRAVE)]
        self.assertEqual(selection(s,menu,1,1,False,[]),[1])
        zones[4] = 24
        self.assertIsNone(selection(s,menu,1,1,False,[]))
        rows[5][3] = rows[6][1] = slot(3)
        self.assertEqual(selection(s,menu,1,1,False,[]),[1])
        zones[2] = 21
        self.assertIsNone(selection(s,menu,1,1,False,[]))
        zones[2] = 20
        for field,value in ((1,0),(2,slot(2)),(3,slot(GRAVE)+128),(4,100)):
            old, rows[4][field] = rows[4][field],value
            self.assertIsNone(selection(s,menu,1,1,False,[]))
            rows[4][field] = old
        s.asked[0]["end"] = 8
        self.assertIsNone(selection(s,menu,1,1,False,[]))
        s.asked[0]["end"] = 9
        hand = [20,22]
        s.pile = lambda p,z:[10,12] if z==GRAVE else hand if z==HAND else []
        s.uid = lambda p,z,i:hand[i] if z==HAND else 0
        s.e = lambda *args:0
        rows[3][2] = rows[4][2] = slot(HAND,False)
        self.assertEqual(selection(s,menu,1,1,False,[]),[1])
        self.assertEqual(hand,[20,22])
        rows[4][2] += 64
        self.assertIsNone(selection(s,menu,1,1,False,[]))

    def test_grave_equip_belongs_to_the_open_link_and_public_slot(self):
        stays = {i:(i,0,GRAVE,100) for i in (10,12)}
        rows = [["ChainRun",0,3,1,150],["ChainStep",0,3,0,150],
                ["CardMove",0,slot(GRAVE)+64,slot(10),100],
                ["CardEquip",10<<8,3<<8,0,100]]
        link = dict(number=1,state=1,player=0,zone=3,card=150,uid=20)
        s = SimpleNamespace(him=0,cursor=2,next=0,asked=[dict(end=4)],want=rows,
            seat=SimpleNamespace(stays=stays),waiting=("RunList",0,6,0,0),
            arrivals=SimpleNamespace(by_row={2:stays[10]}),uid=lambda p,z,i:20,
            e=lambda op,p,z,*args:int(z==3),pile=lambda p,z:[10,12] if z==GRAVE else [],
            card=lambda u:150 if u==20 else 100,
            public=SimpleNamespace(resolving=1,said=dict(text=313,mix=[]),chain=[link]))
        menu = [(100,12,GRAVE),(100,10,GRAVE)]
        self.assertEqual(selection(s,menu,1,1,False,[]),[1])
        for i,j in ((0,3),(1,1),(2,2),(2,3),(3,1),(3,2),(3,4)):
            rows[i][j] ^= 1
            self.assertIsNone(selection(s,menu,1,1,False,[]))
            rows[i][j] ^= 1
        rows[2][3],rows[3][1] = slot(12),12<<8
        self.assertIsNone(selection(s,menu,1,1,False,[]))
        rows[2][3],rows[3][1] = slot(10),10<<8
        s.e = lambda *args:1
        self.assertIsNone(selection(s,menu,1,1,False,[]))
        s.e = lambda op,p,z,*args:int(z==3)
        link["uid"] = 22
        self.assertIsNone(selection(s,menu,1,1,False,[]))
        s.uid = lambda *args:10
        link["uid"] = 10
        link["card"] = rows[0][4] = rows[1][4] = 100
        self.assertIsNone(selection(s,menu,1,1,False,[]))

    @patch.dict("duelframe.shadow.piles.CARD_TYPES",{101:1})
    @patch("duelframe.shadow.piles.EXTRA_MONSTERS",frozenset({101}))
    def test_a_draw_can_follow_a_complete_extra_return_group(self):
        stays = {i:(i,0,GRAVE,101) for i in (20,22)}
        rows = [["CardLockon",0,272,1,0],["CardMove",0,slot(GRAVE)+64,slot(EXTRA,False),101],
                ["CardLockon",0,16,1,0],["CardMove",0,slot(GRAVE),slot(EXTRA,False),101],
                ["CardMove",9 << 16,slot(DECK,False),26,0],["ChainEnd",0,8,1,80]]
        s = SimpleNamespace(him=0,cursor=0,next=0,asked=[dict(end=6)],want=rows,
            arrivals=SimpleNamespace(by_row={1:stays[22],3:stays[20]}),seat=SimpleNamespace(stays=stays),
            pile=lambda p,z:[20,22] if z==GRAVE else [],card=lambda u:101,
            public=SimpleNamespace(resolving=1,chain=[dict(number=1,state=1,player=0,zone=8,card=80)]))
        menu = [(101,20,GRAVE),(101,22,GRAVE)]
        s.e = lambda *args:0
        self.assertIsNone(selection(s,menu,2,2,True,[]))
        s.e = lambda op,p,z:1 if z==DECK else 0
        s.public.chain.append(dict(number=2,state=1))
        self.assertIsNone(selection(s,menu,2,2,True,[]))
        s.public.chain.pop()
        self.assertEqual(selection(s,menu,2,2,True,[]),[1,0])
        self.assertIsNone(selection(s,menu,1,2,True,[]))
        for i,j in ((4,1),(4,2),(4,3),(4,4),(5,1),(5,2),(5,4)):
            rows[i][j] ^= 1
            self.assertIsNone(selection(s,menu,2,2,True,[]))
            rows[i][j] ^= 1

    @patch.dict("duelframe.shadow.piles.CARD_TYPES",{101:1,102:2})
    @patch("duelframe.shadow.piles.EXTRA_MONSTERS",frozenset())
    def test_grave_recovery_selects_one_copy_then_adds_the_source(self):
        stays = {10:(1,0,GRAVE,101),12:(2,0,GRAVE,101),14:(3,0,GRAVE,102)}
        rows = [["ChainRun",0,GRAVE,1,102],["ChainStep",0,GRAVE,0,102],
                ["CardMove",0,slot(GRAVE)+128,slot(HAND,False)+64,101],["CardLockon",0,269,2,101],
                ["CardMove",0,slot(GRAVE)+64,slot(HAND,False)+128,102],["CardLockon",0,525,2,102],
                ["ChainEnd",0,GRAVE,1,102]]
        link = dict(player=0,zone=GRAVE,card=102,uid=14,state=1,number=1)
        s = SimpleNamespace(him=0,cursor=2,next=0,asked=[dict(end=7)],want=rows,
            waiting=("RunList",0,73,0,0),public=SimpleNamespace(resolving=1,chain=[link],said=dict(text=88,mix=[])),
            seat=SimpleNamespace(stays=stays),arrivals=SimpleNamespace(by_row={2:stays[10],4:stays[14]}),
            pile=lambda p,z:[10,12,14] if z==GRAVE else [18],card=lambda u:stays[u][3])
        menu = [(101,12,GRAVE),(101,10,GRAVE)]
        self.assertEqual(selection(s,menu,1,1,True,[]),[1])
        self.assertIsNone(selection(s,menu+[(102,14,GRAVE)],1,1,True,[]))
        self.assertIsNone(selection(s,menu+[menu[1]],1,1,True,[]))
        for mid in (101,102):
            with patch("duelframe.shadow.piles.EXTRA_MONSTERS",frozenset({mid})):
                self.assertIsNone(selection(s,menu,1,1,True,[]))
        for i,j in ((0,3),(1,4),(2,2),(2,3),(3,2),(4,2),(4,4),(5,4),(6,3)):
            rows[i][j] ^= 1
            self.assertIsNone(selection(s,menu,1,1,True,[]))
            rows[i][j] ^= 1
        s.arrivals.by_row[4] = stays[12]
        self.assertIsNone(selection(s,menu,1,1,True,[]))

    @patch.dict("duelframe.shadow.piles.CARD_TYPES",{101:1,102:1})
    @patch("duelframe.shadow.piles.EXTRA_MONSTERS",frozenset({101}))
    def test_extra_deck_insertion_index_is_visible_only_to_its_owner(self):
        stays = {10:(1,0,GRAVE,101),12:(2,0,GRAVE,101),14:(3,0,GRAVE,102)}
        rows = [["CardLockon",0,528,1,0],["CardMove",0,slot(GRAVE)+128,slot(EXTRA,False)+128,101],
                ["CardLockon",0,272,1,0],["CardMove",0,slot(GRAVE)+64,slot(DECK,False),102]]
        s = SimpleNamespace(him=1,cursor=0,next=0,asked=[dict(end=4)],want=rows,
            seat=SimpleNamespace(stays=stays),arrivals=SimpleNamespace(by_row={1:stays[10],3:stays[14]}),
            pile=lambda p,z:[10,12,14] if z==GRAVE else [16,18],card=lambda u:stays[u][3])
        menu = [(101,12,GRAVE),(101,10,GRAVE),(102,14,GRAVE)]
        self.assertEqual(selection(s,menu,1,2,True,[]),[1,2])
        s.him = 0
        self.assertIsNone(selection(s,menu,1,2,True,[]))
        rows[1][3] = slot(EXTRA,False)
        self.assertEqual(selection(s,menu,1,2,True,[]),[1,2])
        s.him = 1
        self.assertIsNone(selection(s,menu,1,2,True,[]))
        rows[1][3] = slot(EXTRA,False)+128
        rows[2] = ["CardLockon",0,BANISHED,1,0]
        rows[3] = ["CardMove",0,slot(BANISHED),slot(EXTRA,False)+192,101]
        stays[14] = (3,0,BANISHED,101)
        s.arrivals.by_row[3] = stays[14]
        state = {GRAVE:[10,12,16],BANISHED:[14],EXTRA:[18,20]}
        s.pile = lambda p,z:state[z]
        s.up = lambda p,i:True
        menu[2] = (101,14,BANISHED)
        self.assertEqual(selection(s,menu,1,2,True,[]),[1,2])
        rows[3][3] -= 64
        self.assertIsNone(selection(s,menu,1,2,True,[]))
        rows[3][3] += 64
        state[EXTRA][0] = 14
        self.assertIsNone(selection(s,menu,1,2,True,[]))

    @patch.dict("duelframe.shadow.piles.CARD_TYPES", {101:1,102:1})
    @patch("duelframe.shadow.piles.EXTRA_MONSTERS",frozenset({102}))
    def test_interleaved_highlights_use_the_public_exit_not_the_last_equal_card(self):
        s = self.seat
        for i, uid in enumerate((20, 22, 24)):
            s.event("CardMove", uid, slot(i), slot(GRAVE)+64*i, None)
        for top, uid in ((2, 24), (1, 20)):
            s.event("CardLockon", 0, top << 8 | GRAVE, 1, None)
            s.event("CardMove", uid, slot(GRAVE)+64*top, slot(DECK, False), None)
        history = Arrivals()
        history.read(0, s.log, s.pile_refs)
        seat = SimpleNamespace(stays={u:(i+1,0,GRAVE,101) for i,u in enumerate((20,22,24))})
        actor = SimpleNamespace(him=0, arrivals=history, seat=seat, cursor=3, next=0, asked=[dict(end=7)],
                                want=s.log, pile=lambda p,z:[20,22,24], card=self.game.card)
        cards = [(101,u,GRAVE) for u in (20,22,24)]
        self.assertEqual(selection(actor, cards, 1, 2, True, []), [2,0])
        s.log[4][3] = slot(EXTRA,False)
        self.assertIsNone(selection(actor, cards, 1, 2, True, []))
        history.by_row[4] = seat.stays[24] = (3,0,GRAVE,102)
        actor.card = lambda uid:seat.stays[uid][-1]
        s.log[4][4] = 102
        cards[2] = (102,24,GRAVE)
        self.assertEqual(selection(actor, cards, 1, 2, True, []), [2,0])
        for dest in (slot(DECK,False),slot(EXTRA,False) | 1,slot(EXTRA,False)+64,slot(BANISHED)):
            s.log[4][3] = dest
            self.assertIsNone(selection(actor, cards, 1, 2, True, []))
        history.by_row[4] = seat.stays[24] = (3,0,GRAVE,101)
        s.log[4][4] = 101
        cards[2] = (101,24,GRAVE)
        s.log[4][3] = slot(DECK,False)
        self.assertIsNone(selection(actor, cards, 1, 1, True, []))
        self.assertIsNone(selection(actor, cards, 1, 2, False, []))
        self.assertIsNone(selection(actor, cards[1:], 1, 2, True, []))
        self.assertIsNone(selection(actor, cards + cards[:1], 1, 2, True, []))
        for i, col in ((5,1),(5,2),(5,3),(6,1),(6,2),(6,3),(6,4)):
            s.log[i][col] ^= 1
            self.assertIsNone(selection(actor, cards, 1, 2, True, []))
            s.log[i][col] ^= 1
        actor.asked[0]["end"] -= 1
        self.assertIsNone(selection(actor, cards, 1, 2, True, []))
        actor.asked[0]["end"] = 8
        self.assertIsNone(selection(actor, cards, 1, 3, True, []))
        s.log.append(["CardMove", 0, slot(GRAVE), slot(DECK, False), 101])
        history.read(7, s.log[-1:], [[7, 2]])
        self.assertIsNone(selection(actor, cards, 1, 3, True, []))

    def test_journal_checks_every_reference_in_the_posted_interval(self):
        for refs in ([[0, 1], [1, 2]], [[1, 2]], [[0, 1], [1, 1]], [[0, True], [1, 2]]):
            seen, frames = Observations(), Frames(lambda v:v)
            for i in range(2):
                question = dict(frame={"subtype":i}, prediction={}, events=[],
                                facts=dict(log_at=i, log=[["CardLockon", 0, GRAVE, 0, 0]],
                                           ask=["RunList", 0, 6, 0], pile_refs=[[i, i+1]]))
                seen.observe(question)
                if not i:
                    frames.keep(question)
            posted = frames.post(question)
            posted["facts"]["pile_refs"] = refs
            if len(refs) == 2 and type(refs[0][1]) is int and refs[-1][1] == 2:
                seen.compare(posted, 0)
                self.assertEqual(seen.matched, 1)
            else:
                with self.assertRaisesRegex(ValueError, "pile references"):
                    seen.compare(posted, 0)
