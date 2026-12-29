"""Consecutive placements proven by visible callbacks and real instances."""
from collections import Counter
from types import SimpleNamespace
import unittest

from duelframe.shadow import continuation
from duelframe.shadow.base import DECK, HAND, OUT
from duelframe.shadow.rules import Rules


class Table:
    def __init__(self):
        self.cards = {}
        self.up = set()
        self.deck = 1

    def __call__(self, name, player, zone, *args):
        if name == "DuelGetCardNum":
            if zone == HAND:
                return 3
            return self.deck if zone == DECK else sum(k[:2] == (player, zone) for k in self.cards)
        if name == "DuelGetCardFace":
            return int((player,zone,*args) in self.up)
        raise AssertionError(name)

    def dialog(self):
        return dict(mix=self.mix)


class Groups(unittest.TestCase):
    def scene(self, kind, p=0):
        s = Rules()
        z = 2 if kind == 93 else 8
        actor, old, other = 18+p, 20+p, 22+p
        s.e, s.me, s.him, s.next = Table(), 1-p, p, 1
        s.stats = Counter()
        s.whose = lambda n: 0
        s.uid = lambda *slot: s.e.cards.get(slot, 0)
        s.card = lambda u: {actor: 501, old: 712, other: 712}.get(u)
        s.waiting = ("RunDialog", 3, kind, 0, p)
        s.e.mix = [[1,327],[5,712]]
        link = dict(number=1, uid=actor, state=1, card=501, zone=z, player=p, effect=7, targets=[])
        s.public = SimpleNamespace(said=dict(text=450,mix=[]), chain=[link], activating=None, locked=[], resolving=1)
        source = [p*257,z,1,501]
        run, step = ["ChainRun", *source], ["ChainStep",p*257,z,0,501]
        if kind == 93:
            s.e.cards = {(p,OUT,0):actor, (p,9,0):old}
            origin = p | z << 1 | 1 << 14
            s.want = [["CardHappen",origin,501,7 << 16,501],
                      ["CardMove",1 << 24,origin,p | OUT << 1 | 1 << 14,501],
                      ["ChainSet",*source], run, step,
                      ["CardMove",13 << 16,p | DECK << 1,p | 9 << 1 | 1 << 14,712],
                      ["CardMove",13 << 16,p | DECK << 1,p | 7 << 1 | 1 << 14,713],
                      ["DeckShuffle",p,0,0,0]]
            s.uids = [actor,actor,actor,actor,0,old]
        else:
            s.e.cards = {(p,z,0):actor, (p,0,0):old, (p,1,0):other}
            s.want = [run,step]
            for position in range(3):
                s.want += [["RunSpSummon",p | position << 1 | 3 << 14,0,0,712],
                           ["CutinSuccess",p,0,p << 12 | 5,712]]
            s.uids = [actor,0,old,old,other,other]
        s.e.up.update(s.e.cards)
        s.want.append(["ChainEnd",*source])
        s.cursor = len(s.uids)
        s.asked = [dict(end=0), dict(end=len(s.want))]
        return s

    def proof(self, s):
        return continuation.another(s, s.waiting[2], s.e.mix)

    def test_single_response_for_both_players(self):
        for p in (0,1):
            for kind in (35,93):
                s = self.scene(kind,p)
                self.assertEqual(s.ways(), [[("DuelDlgSetResult",1)]])
                self.assertEqual(s.stats["repeat confirmed by public group"], 1)

    def test_disclosed_hand_origin_and_defending_source(self):
        s = self.scene(93)
        s.want[1][2] |= 1 << 15
        s.want[5][2] = HAND << 1 | 3 << 6
        self.assertTrue(self.proof(s))
        s.want[5][4] = 0
        self.assertFalse(self.proof(s))

    def test_all_events_are_required_in_the_observed_interval(self):
        for kind in (35,93):
            for i in range(len(self.scene(kind).want)):
                s = self.scene(kind)
                s.want[i][0] = "CardUpdate"
                self.assertFalse(self.proof(s))
            s = self.scene(kind)
            s.asked[0]["end"] = 1
            self.assertFalse(self.proof(s))
            s.asked[0]["end"] = 0
            s.asked[1]["end"] -= 1
            self.assertFalse(self.proof(s))

    def test_replaced_actor_repeated_instance_or_occupied_destination(self):
        for kind in (35,93):
            s = self.scene(kind)
            s.public.chain[0]["uid"] = 37
            self.assertFalse(self.proof(s))
            s = self.scene(kind)
            s.e.up.clear()
            self.assertFalse(self.proof(s))
            s = self.scene(kind)
            s.e.cards[0,7 if kind == 93 else 2,0] = 49
            self.assertFalse(self.proof(s))
            s = self.scene(kind)
            s.uids[-1] = 18
            self.assertFalse(self.proof(s))
            s = self.scene(kind)
            s.e.mix[1][1] = 711
            self.assertFalse(self.proof(s))
        s = self.scene(35)
        s.want[6][1] = s.want[2][1]
        self.assertFalse(self.proof(s))
        s = self.scene(93)
        s.e.deck = 0
        self.assertFalse(self.proof(s))

    def test_earlier_cost_requires_the_same_pending_public_link(self):
        s = self.scene(93,1)
        pending = dict(s.public.chain[0], now=[1,OUT,0], state=0)
        pending.pop("uid")
        facts = dict(chain=[pending], resolving=None, activating=None, locked=[], log_at=0, log=s.want[:3])
        board = dict(my_player=0, counts=[[0]*19 for _ in range(2)],
                     cards=[dict(player=1, locate=OUT, index=0, card_id=501, face_up=True)])
        board["counts"][1][OUT] = 1
        s.asked[0] = dict(end=3, said=[dict(facts=facts, frame=dict(board=board))])
        self.assertTrue(self.proof(s))
        s.next = 2
        s.asked.insert(0, dict(end=0))
        for boundary in (0,1,2,3):
            s.asked[0]["end"] = boundary
            facts.update(log_at=boundary, log=s.want[boundary:3])
            self.assertEqual(self.proof(s), boundary == 0)
        s.asked[0] = dict(end=3, said=[dict(facts=dict(facts, log_at=0, log=s.want[:3]), frame=dict(board=board))])
        self.assertTrue(self.proof(s))
        facts["log_at"] = 0
        self.assertFalse(self.proof(s))
        s.asked.pop(0)
        s.next = 1
        facts.update(log_at=0, log=s.want[:3])
        pending["effect"] += 1
        self.assertFalse(self.proof(s))
        pending["effect"] -= 1
        board["cards"][0]["face_up"] = False
        self.assertFalse(self.proof(s))
        board["cards"][0]["face_up"] = True
        s.asked[0]["end"] = 4
        self.assertFalse(self.proof(s))

    def test_placement_effect_and_public_cost_must_agree(self):
        for change in (dict(effect=0), dict(effect=8), dict(targets=[dict(uid=24)])):
            s = self.scene(93)
            s.public.chain[0].update(change)
            self.assertFalse(self.proof(s))
        s = self.scene(93)
        s.e.cards[0,OUT,1] = 24
        self.assertFalse(self.proof(s))
        s = self.scene(93)
        s.public.chain[0]["uid"] = 19
        s.uids[:4] = [19]*4
        s.e.cards[0,OUT,0] = 19
        s.card = lambda u: {19:501,20:712}.get(u)
        self.assertFalse(self.proof(s))

    def test_seat_bit_in_success_and_generated_instance(self):
        s = self.scene(35,1)
        s.want[7][3] = 5
        self.assertFalse(self.proof(s))
        s = self.scene(35,1)
        s.e.cards[1,1,0] = 22
        s.uids[-2:] = [22,22]
        s.card = lambda u: {19:501,21:712,22:712}.get(u)
        self.assertFalse(self.proof(s))

    def test_one_hand_placement_uses_only_the_public_count(self):
        s = self.scene(93)
        s.want[6][2] = HAND << 1 | 2 << 6
        self.assertTrue(self.proof(s))
        s.want[6][2] = HAND << 1 | 3 << 6
        self.assertFalse(self.proof(s))
        s.want[6][2] = HAND << 1
        s.want[5][2] = HAND << 1
        self.assertFalse(self.proof(s))
