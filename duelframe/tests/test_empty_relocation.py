"""A position hint with no physical move must not create an SDK entity."""
import unittest
from types import SimpleNamespace

from duelframe.room import wire
from duelframe.room.field import Card, Field
from duelframe.room.tell import Teller


class Relocation(unittest.TestCase):
    def setUp(self):
        t = self.t = Teller(SimpleNamespace(md={77:17}, art={}))
        t.field, t.out = Field(0), []
        t.board = dict(counts=[[0]*18,[0]*18], cards=[])
        t.applied_link = t.resolving = 2
        t.running_link = (0,9,17)
        t.rows = [["CardMove",65536,0,8,0], ["ChainEnd",0,9,2,77]]

    def test_only_a_confirmed_empty_transition_is_silent(self):
        t = self.t
        t.CardMove(0, *t.rows[0][1:])
        self.assertEqual(t.out, [])
        self.assertIsNone(t.field.on(0,4))
        self.assertTrue(t.empty_relocation(0,*t.rows[0][1:]))
        for row, field, change in ((0,4,77), (0,1,0), (0,3,9), (0,2,16384), (1,3,1), (1,2,8)):
            old = t.rows[row][field]
            t.rows[row][field] = change
            self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))
            t.rows[row][field] = old

    def test_same_zone_placeholder_still_requires_an_empty_cell(self):
        t = self.t
        t.rows[0][3] = t.rows[0][2]
        t.CardMove(0,*t.rows[0][1:])
        self.assertEqual(t.out,[])
        t.field.zones[0,wire.MZONE,0] = Card()
        self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))
        t.field.zones.clear()
        t.board["counts"][0][0] = 1
        self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))

    def test_legacy_same_side_relocation_accepts_a_single_owner_bit(self):
        t = self.t
        t.conversion_version = 14
        t.running_link = (1,9,17)
        t.rows = [["CardMove",65536,1,9,0],["ChainEnd",1,9,2,77]]
        self.assertTrue(t.empty_relocation(0,*t.rows[0][1:]))
        t.CardMove(0,*t.rows[0][1:])
        self.assertEqual(t.out,[])

    def test_same_empty_opposing_cell_before_a_lower_link_is_disabled(self):
        t = self.t
        t.resolving = t.applied_link = 3
        t.running_link = (1,9,17)
        t.chain_cards = {3:(1,9,17,12),2:(0,11,17,11),1:(1,6,17,11)}
        t.rows = [["CardMove",65536,4,4,0],["ChainEnd",257,9,3,77],
                  ["ChainRun",0,11,2,77],["ChainStep",0,11,0,77],["CardDisable",0,0,1,77],
                  ["ChainEnd",0,11,2,77],["ChainRun",257,6,1,77],["ChainEnd",257,6,1,77]]
        t.CardMove(0,*t.rows[0][1:])
        self.assertFalse(t.out)
        self.assertIsNone(t.field.on(0,2))
        for row,col,bad in ((0,3,2),(1,1,0),(4,3,2),(4,4,99)):
            old,t.rows[row][col] = t.rows[row][col],bad
            self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))
            t.rows[row][col] = old
        t.rows.insert(-1,["ChainStep",257,6,0,77])
        self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))
        t.rows.pop(-2)
        t.conversion_version = 14
        self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))

    def test_empty_opposing_back_row_does_not_create_a_face_down_monster(self):
        for p in (0,1):
            t = self.t
            owner = 1-p
            t.running_link = (owner,9,17)
            t.chain_cards = {2:(owner,9,17,12),1:(owner,2,17,11)}
            t.rows = [["CardMove",0,16+p,4+p,0],["ChainEnd",257*owner,9,2,77],
                      ["ChainRun",257*owner,2,1,77],["ChainStep",257*owner,2,0,77]]
            t.CardMove(0,*t.rows[0][1:])
            self.assertFalse(t.out)
            self.assertIsNone(t.field.on(p,2))
            for key in ((p,wire.SZONE,1),(p,wire.MZONE,2)):
                t.field.zones[key] = Card()
                self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))
                t.field.zones.clear()
            for pos in (2,8):
                t.board["counts"][p][pos] = 1
                self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))
                t.board["counts"][p][pos] = 0
            for col,bad in ((1,3<<16),(2,16+owner),(2,26+p),(3,12+p),(4,77)):
                old,t.rows[0][col] = t.rows[0][col],bad
                self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))
                t.rows[0][col] = old
            t.conversion_version = 14
            self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))
            t.conversion_version = wire.CONVERSION_VERSION

    def test_actual_facedown_move_preserves_the_anonymous_instance(self):
        t = self.t
        card = Card()
        t.field.zones[0,wire.MZONE,0] = card
        t.CardMove(0,*t.rows[0][1:])
        self.assertIsNone(t.field.on(0,0))
        self.assertIs(t.field.on(0,4),card)
        self.assertEqual(len(t.out),1)
        self.assertEqual(t.out[0][0],wire.MOVE)
        self.assertEqual(t.out[0][5:12],bytes([0,wire.MZONE,0,wire.CLOSED,0,wire.MZONE,4]))

    def test_another_zone_can_turn_up_before_the_next_seat_question(self):
        t = self.t
        t.rows[0][3] = 0
        t.applied_link = t.resolving = t.rows[1][3] = 1
        t.rows.extend([["PhaseChange",1,3,0,0],["BattleAttack",1025,0,4,0],
                       ["BattleRun",1000,0,6,0],["LifeDamage",0,-1000,257,0],
                       ["CardFlipTurn",16403,1,0,77],["RunDialog",1,4,77,0],
                       ["ChainSet",257,9,1,77],["ChainRun",257,9,1,77],
                       ["ChainStep",257,9,0,77],["ChainEnd",257,9,1,77]])
        self.assertTrue(t.empty_relocation(0,*t.rows[0][1:]))
        t.rows.append(["LifeSet",1,4000,0,0])
        self.assertTrue(t.empty_relocation(0,*t.rows[0][1:]))
        for event in ("CardFlipTurn","RunSummon","CardSet"):
            for owner,z in ((1,0),(0,4),(0,0)):
                t.rows[6] = ([event,owner,z,0,0] if event=="CardSet" else
                             [event,1<<14 | z<<1 | owner,1,0,77])
                self.assertEqual(t.empty_relocation(0,*t.rows[0][1:]),bool(owner or z))

    def test_confirmed_summon_can_use_an_empty_cell_before_next_snapshot(self):
        t = self.t
        t.chain_cards = {2:(0,9,17,11),1:(0,2,17,12)}
        t.rows.extend([["ChainRun",0,2,1,77],["ChainStep",0,2,0,77],["ChainEnd",0,2,1,77],
                       ["CardMove",196608,16416,16384,77],["RunSpSummon",16384,0,0,77],
                       ["CutinSuccess",0,0,4,77],["PhaseChange",0,3,0,0],
                       ["BattleAttack",0,1,2,0],["BattleRun",800,0,260,0],["LifeDamage",0,-800,257,0]])
        t.board["counts"][0][0] = 1
        t.board["cards"] = [dict(player=0,locate=0,index=0,card_id=77,face_up=True)]
        t.CardMove(0,*t.rows[0][1:])
        self.assertEqual(t.out,[])
        self.assertIsNone(t.field.on(0,4))
        for flags in (0x805,0x84,0x4004,4):
            t.rows[7][3] = flags
            self.assertTrue(t.empty_relocation(0,*t.rows[0][1:]))
        for row,col,bad in ((5,1,0),(5,2,16392),(5,2,62),(5,2,32),(5,3,0),
                            (6,1,16386),(6,4,78),(7,1,1),(7,3,0),(7,3,0x104),(7,4,78),(9,1,1024)):
            saved = t.rows[row][col]
            t.rows[row][col] = bad
            self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))
            t.rows[row][col] = saved
        t.board["cards"][0]["card_id"] = 78
        self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))
        t.board["cards"].clear()
        t.board["counts"][0][0] = 0
        self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))
        t.rows.append(["CardMove",0,16384,16416,77])
        self.assertTrue(t.empty_relocation(0,*t.rows[0][1:]))
        t.rows[-1][4] = 78
        self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))

    def test_resolving_a_lower_link_does_not_create_anonymous_monsters(self):
        t = self.t
        t.chain_cards = {2:(0,9,17,11),1:(1,16,17,12)}
        t.rows.extend([["ChainRun",257,16,1,77],["ChainStep",257,16,0,77]])
        t.CardMove(0,*t.rows[0][1:])
        self.assertEqual(t.out,[])
        self.assertIsNone(t.field.on(0,2))
        self.assertIsNone(t.field.on(0,4))
        for i,k,x in ((2,1,0),(2,2,9),(2,3,2),(3,3,1),(3,4,78)):
            before = t.rows[i][k]
            t.rows[i][k] = x
            self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))
            t.rows[i][k] = before
        for extra in (["CardMove",0,8,16416,77],t.rows[2],t.rows[3],["PhaseChange",0,4,0,0]):
            t.rows.append(extra)
            self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))
            t.rows.pop()
        t.rows.append(["ChainEnd",257,16,1,77])
        self.assertTrue(t.empty_relocation(0,*t.rows[0][1:]))
        t.disabled.add(1)
        self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))

    def test_phase_cannot_pass_an_unresolved_link(self):
        t = self.t
        t.applied_link = t.resolving = t.rows[-1][3] = 3
        t.chain_cards = {3:(0,9,17,11),2:(1,16,17,12),1:(1,12,17,13)}
        t.rows.extend([["ChainRun",257,16,2,77],["ChainStep",257,16,0,77],["ChainEnd",257,16,2,77]])
        for row in (["PhaseChange",1,3,0,0],["BattleAttack",513,0,2,0]):
            t.rows.append(row)
            self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))
            t.rows.pop()
        t.rows.extend([["ChainRun",257,12,1,77],["ChainStep",257,12,0,77]])
        self.assertTrue(t.empty_relocation(0,*t.rows[0][1:]))
        del t.chain_cards[2]
        del t.rows[2:5]
        self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))

    def test_both_seats_ignore_the_same_empty_move_despite_different_next_questions(self):
        t = self.t
        t.chain_cards = {2:(0,9,17,11),1:(0,16,17,12)}
        t.rows.append(["ChainSet",0,6,2,77])
        self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))
        t.rows.pop()
        t.rows.extend([["ChainRun",0,16,1,77],["ChainStep",0,16,0,77]])
        self.assertTrue(t.empty_relocation(0,*t.rows[0][1:]))
        t.rows.extend([["CardMove",0,30,16416,77],["DeckShuffle",0,0,0,0],
                       ["ChainEnd",0,16,1,77],["PhaseChange",0,3,0,0],
                       ["CardHappen",16396,77,720896,77],["CardLockon",1,4,0,0],
                       ["ChainSet",0,6,1,77],["ChainRun",0,6,1,77],["ChainStep",0,6,0,77],
                       ["CardMove",65536,16393,16389,77],["ChainEnd",0,6,1,77],
                       ["BattleAttack",1536,1,2,0],["TurnChange",1,0,0,0]])
        t.CardMove(0,*t.rows[0][1:])
        self.assertEqual(t.out,[])
        for row in (["CardMove",0,30,8,0],["CardMove",0,16384,16416,77],
                    ["CardLockon",0,4,0,0],["CardHappen",16384,77,0,77],["MonstShuffle",0,1,0,0]):
            with self.subTest(row=row):
                t.rows.append(row)
                self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))
                t.rows.pop()
        del t.rows[10]
        self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))

    def test_anonymous_monsters_and_later_moves_remain_real(self):
        t = self.t
        for z in (0,4):
            t.board["counts"][0][z] = 1
            self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))
            t.board["counts"][0][z] = 0
            t.field.zones[0,wire.MZONE,z] = Card()
            self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))
            t.field.zones.clear()
        t.rows.append(["CardMove",0,8,16416,77])
        self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))

    def test_require_a_known_active_link_and_unchanged_endpoints(self):
        t = self.t
        t.rows.extend([["PhaseChange",1,3,0,0], ["BattleAttack",513,0,2,0]])
        self.assertTrue(t.empty_relocation(0,*t.rows[0][1:]))
        for attack in (["BattleAttack",513,0,4,0], ["BattleAttack",0,1,2,0]):
            t.rows.append(attack)
            self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))
            t.rows.pop()
        t.running_link = (0,9,0)
        t.rows[1][4] = 99
        self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))
        t.running_link = (0,9,17)
        t.rows[1][4] = 77
        for collection in (t.negated, t.disabled):
            collection.add(2)
            self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))
            collection.clear()
        t.board["counts"][0][0] = False
        self.assertFalse(t.empty_relocation(0,*t.rows[0][1:]))
        t.board["counts"][0][0] = 0
        t.rows.insert(0, ["CardMove",0,8,16416,77])
        self.assertFalse(t.empty_relocation(1,*t.rows[1][1:]))
