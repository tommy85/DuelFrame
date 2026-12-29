"""Observable differences between requesting a skipped Battle Phase and ending directly."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch

from duelframe.live.player import Player
from duelframe.shadow.client import OutOfSync

from duelframe.shadow import engine
from duelframe.shadow.rules import Rules


def observation(end, players):
    return dict(end=end, said=[dict(facts=dict(players=players))])


class SkippedBattle(unittest.TestCase):
    def setUp(self):
        s = self.rules = Rules()
        s.me, s.him, s.cursor, s.next = 1, 0, 0, 0
        self.record = [s.him, 123, 1024, 0]
        s.e = Mock(return_value=1)
        s.e.ints.return_value = self.record
        s.want = [["PhaseChange", 0, 5, 0, 0]]
        s.asked = [observation(0, [self.record]), observation(1, [])]

    def test_only_the_first_public_state_after_the_exit_is_evidence(self):
        s = self.rules
        self.assertTrue(s.battle_skipped())
        s.asked.insert(1, observation(1, [self.record]))
        self.assertFalse(s.battle_skipped())
        s.asked = [observation(0, [self.record])]
        self.assertFalse(s.battle_skipped())
        s.asked.append(observation(1, None))
        self.assertFalse(s.battle_skipped())

    def test_next_turn_before_draw_is_still_evidence(self):
        s = self.rules
        s.want.extend([["TurnChange", 1, 0, 0, 0], ["PhaseChange", 1, 0, 0, 0]])
        s.asked = [observation(3, [])]
        self.assertTrue(s.battle_skipped())
        s.want.insert(1, ["CardHappen", 0, 5, 0, 0])
        self.assertFalse(s.battle_skipped())

    def test_another_player_source_or_kind_cannot_prove_battle_entry(self):
        for i, value in enumerate([1, 0, 512]):
            with self.subTest(index=i):
                self.rules.e.ints.return_value = self.record[:i] + [value] + self.record[i+1:]
                self.assertFalse(self.rules.battle_skipped())

    def test_an_end_phase_effect_can_ask_the_other_seat_to_place_first(self):
        s = self.rules
        s.want = [["CardMove",0,16389,16419,50],["PhaseChange",0,5,0,0],
                  ["CardHappen",36,41,0,41]]
        s.cursor,s.uids = 1,[13,0,0]
        s.asked = [observation(1,[self.record]),observation(3,[])]
        q = s.asked[1]
        q["ask"] = ["WaitInput",7,81,-1]
        data = q["said"][0]
        f = data["facts"]
        f.update(ask=q["ask"],placing=dict(card=50,seen=True,at=[1,17,0]),
                 happened=[dict(turn=3,player=0,zone=18,card=41,effect=0)],chain=[],locked=[])
        counts = [[0]*18 for _ in range(2)]
        counts[1][17] = 2
        card = dict(player=1,locate=17,index=0,card_id=50,face_up=True)
        board = dict(cards=[card,dict(card,index=1,face_up=False,card_id=0)],
                     counts=counts,my_player=1,turn_player=0,turn=3,phase=5)
        target = dict(api="target",args=[1,2,0,12])
        data["frame"] = dict(board=board,window="WaitInput",subtype=7,choices=[target])
        s.seat = SimpleNamespace(stays={13:(8,1,17,50)})
        s.arrivals = SimpleNamespace(entered={8:1})
        s.uid = lambda p,z,i:13 if (p,z,i)==(1,17,0) else 0
        s.up = lambda p,i:i==0
        s.card = {13:50}.__getitem__
        def read(api,*args):
            if api == "DuelGetCardNum":
                return counts[args[0]][args[1]]
            return {"DuelGetTurnNum":3,"DuelWhichTurnNow":0,"DuelGetCurrentPhase":2}.get(api,1)
        s.e.side_effect = read
        self.assertTrue(s.battle_skipped())
        for invalid in (0,-1,True,65536):
            q["ask"][2] = invalid
            self.assertFalse(s.battle_skipped())
        q["ask"][2] = 81
        s.arrivals.movement = {8:3}
        s.seat.pile_entry = {13:3}
        f["pile_names"] = [[1,17,0,50,60,3]]
        self.assertTrue(s.battle_skipped())
        for bad in ([[1,17,0,50,60,4]], [[1,17,0,51,60,3]], [[1,17,0,50,60,3]]*2):
            with patch.dict(f,pile_names=bad):
                self.assertFalse(s.battle_skipped())
        for mapping,change in ((s.seat.pile_entry,{13:4}),(s.arrivals.movement,{8:4})):
            with patch.dict(mapping,change):
                self.assertFalse(s.battle_skipped())
        for obj,change in ((board,dict(phase=4)),(card,dict(face_up=False)),(card,dict(card_id=44)),
                           (s.arrivals.entered,{8:2}), (s.seat.stays,{13:(7,1,17,50)}),
                           (f,dict(chain=[{}])),(f["happened"][0],dict(card=90)),(f["placing"],dict(seen=False)),
                           (f["placing"],dict(at=[1,17,1])),(target,dict(args=[0,1,0,12])),
                           (data["frame"],dict(choices=[])),(f,dict(players=[self.record]))):
            with patch.dict(obj,change):
                self.assertFalse(s.battle_skipped(),change)
        counts[1][2] = 1
        self.assertFalse(s.battle_skipped())

    def test_only_verified_paired_returns_may_precede_our_placement(self):
        s = self.rules
        s.want.extend([["CardHappen", 36, 41, 0, 41], ["CardMove", 0, 16418, 49160, 41]])
        q = s.asked[1] = observation(3, [])
        packet = q["said"][0]
        fact = packet["facts"]
        fact.update(ask=["WaitInput", 7, 0, -1], placing=dict(seen=True, at=[1, 17, 1], card=50), chain=[])
        q["ask"] = fact["ask"].copy()
        cards = [dict(player=0, locate=4, index=0, face_up=True, card_id=41),
                 dict(player=1, locate=17, index=1, face_up=True, card_id=50)]
        counts = [[0]*18, [0]*18]
        counts[0][4], counts[1][17] = 1, 2
        board = dict(cards=cards, counts=counts, turn=2, turn_player=0, phase=5, my_player=1)
        frame = packet["frame"] = dict(board=board, window="WaitInput", subtype=7)
        slots = {(0, 17, 0): 12, (1, 17, 1): 13}
        s.uid = lambda *slot: slots.get(slot, 0)
        s.card = {12: 41, 13: 50}.__getitem__
        s.up = lambda p, i: True
        def read(api, *args):
            if api == "DuelGetCardNum":
                return (1, 2)[args[0]]
            return {"DuelGetTurnNum": 2, "DuelWhichTurnNow": 0}.get(api, 1)
        s.e.side_effect = read
        self.assertTrue(s.battle_skipped())
        for mapping, key, value in ((fact, "players", [self.record]), (fact, "chain", [{}]),
                                    (q, "ask", ["RunDialog", 4, 1, 1]), (q["ask"], 2, 3),
                                    (frame, "window", "RunDialog"), (frame, "subtype", 3),
                                    (board, "turn", 3), (board, "turn_player", 1), (board, "phase", 0),
                                    (board, "my_player", 0), (counts[1], 17, 1), (counts[0], 4, 0),
                                    (counts[0], 17, 1), (board, "counts", [[]]),
                                    (fact["placing"], "seen", False), (fact["placing"], "at", [1, 17, -1]),
                                    (fact["placing"], "card", 51), (cards[0], "face_up", False),
                                    (cards[1], "card_id", 55), (s.want[1], 2, 55), (s.want[2], 1, 65536),
                                    (s.want[2], 2, 34), (s.want[2], 3, 49161)):
            with self.subTest(key=key, value=value):
                saved = mapping[key]
                mapping[key] = value
                self.assertFalse(s.battle_skipped())
                mapping[key] = saved
        slots[0, 4, 0] = 15
        self.assertFalse(s.battle_skipped())

    def test_stale_attachment_and_source_substitution_are_not_consumption(self):
        s = self.rules
        s.asked = [observation(0, []), observation(1, [])]
        self.assertFalse(s.battle_skipped())
        s.next = 1
        self.assertFalse(s.battle_skipped())
        for source in (456, 0):
            s.asked = [observation(0, [self.record]), observation(1, [[s.him, source, 1024, 0]])]
            self.assertFalse(s.battle_skipped())

    def test_same_pile_promotion_precedes_the_second_placement(self):
        s = self.rules
        s.want.extend([["CardHappen",36,77,0,77], ["CardMove",0,16546,16416,77]])
        def read(key,*args):
            if key == "DuelGetCardNum":
                return 3 if args == (0,17) else 0
            return int(key != "DuelWhichTurnNow")
        s.e.side_effect = read
        s.uid = lambda p,z,i: (i+1 if (p,z)==(0,17) and 0<=i<3 else 0)
        s.card = {1:77,2:81,3:82}.__getitem__
        s.up = lambda p,i: True
        q = s.asked[1] = observation(3, [])
        q["ask"] = ["WaitInput", 7, 2, -1]
        packet = q["said"][0]
        packet["facts"].update(ask=q["ask"], placing=dict(seen=True,card=81,at=[0,17,0]))
        counts = [[0]*18,[0]*18]
        counts[0][16:18] = [1,2]
        cards = [dict(player=0, locate=z, index=i, face_up=True, card_id=cid)
                 for z,i,cid in ((16,0,77),(17,0,81),(17,1,82))]
        packet["frame"] = dict(window="WaitInput", subtype=7,
                               board=dict(my_player=1,turn_player=0,phase=5,turn=1,counts=counts,cards=cards))
        self.assertTrue(s.battle_skipped())
        cards[-1]["card_id"] = 83
        self.assertFalse(s.battle_skipped())
        cards[-1]["card_id"] = 82
        s.up = lambda p,i: i != 2
        self.assertFalse(s.battle_skipped())

    def test_discard_before_draw_must_be_the_exact_hand_to_grave_move(self):
        s = self.rules
        s.want.extend([["CardMove",10<<16,410,16416,41], ["TurnChange",1,0,0,0], ["PhaseChange",1,0,0,0]])
        def read(key,*args):
            if key == "DuelGetCardNum":
                return 7 if args == (0,13) else 0
            return int(key not in ("DuelWhichTurnNow", "DuelGetHandCardOpen"))
        s.e.side_effect = read
        s.uid = lambda p,z,i: i+1
        s.real = lambda uid: 0
        s.shown = {}
        s.card = lambda uid: 777
        q = s.asked[1] = observation(4, [])
        q["ask"] = ["WaitInput", 1, 0, -1]
        packet = q["said"][0]
        packet["facts"].update(ask=q["ask"], chain=[])
        counts = [[0]*18,[0]*18]
        counts[0][13],counts[0][16] = 6,1
        card = dict(player=0,locate=16,index=0,face_up=True,card_id=41)
        packet["frame"] = dict(window="WaitInput", subtype=1,
                               board=dict(my_player=1,turn_player=1,phase=0,turn=2,counts=counts,cards=[card]))
        self.assertTrue(s.battle_skipped())
        s.shown[7] = 42
        self.assertFalse(s.battle_skipped())
        s.shown.clear()
        s.real = lambda uid: 42 if uid == 7 else 0
        self.assertFalse(s.battle_skipped())
        s.real = lambda uid: 0
        counts[0][13] = 7
        self.assertFalse(s.battle_skipped())
        counts[0][13] = 6
        card["card_id"] = 42
        self.assertFalse(s.battle_skipped())

    def test_read_once_preserves_duplicate_effects(self):
        s = self.rules
        s.e.return_value = 2
        s.e.ints.return_value = self.record * 2
        self.assertEqual(engine.player_effects(s.e), [self.record, self.record])
        s.e.ints.assert_called_once()
        s.asked = [observation(1, [self.record])]
        self.assertTrue(s.battle_skipped())
        s.e.return_value = 0
        self.assertEqual(engine.player_effects(s.e), [])


class SummonEvidence(unittest.TestCase):
    def test_the_same_player_effect_can_have_a_different_local_instance(self):
        def packet(effects):
            return dict(frame=dict(choices=[dict(api="target",args=[0,3,0,12])]),
                        facts=dict(ask=["WaitInput",8,29,2],players=effects),
                        armed=True,gy_command=2,ed_command=2,attack_targets=1)
        offered = [[1,44,16400,3],[1,44,16400,7],[0,72,1024,8]]
        current = [[0,72,1024,1],[1,44,16400,5],[1,44,16400,3]]
        for issue in ("ok","owner","card","kind","missing","invalid","extra","action","other facts"):
            with self.subTest(issue=issue):
                orig = packet(offered)
                said = packet([r[:] for r in current])
                rows = said["facts"]["players"]
                if issue=="owner":rows[1][0] = 0
                if issue=="card":rows[1][1] += 1
                if issue=="kind":rows[1][2] += 1
                if issue=="missing":rows.pop()
                if issue=="invalid":rows[0][3] = -1
                if issue=="extra":rows[1].append(12)
                if issue=="action":said["frame"]["choices"][0]["args"][1] = 4
                if issue=="other facts":said["facts"]["ask"][2] = 81
                follower = SimpleNamespace(question=Mock(),got=None)
                player = Player(SimpleNamespace(seat=SimpleNamespace(events=[])),follower,Mock(),Mock(),Mock())
                player.planned.append((orig,0,90))
                if issue == "ok":
                    player.confirm_step(said,True)
                    follower.question.assert_called_once_with(said)
                    self.assertEqual(orig["facts"]["players"],offered)
                    self.assertEqual(said["facts"]["players"],current)
                else:
                    with self.assertRaises(OutOfSync):
                        player.confirm_step(said,True)
                    self.assertEqual(len(player.planned),1)
                    follower.question.assert_not_called()
