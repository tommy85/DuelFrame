"""Evidence boundaries for private continuation questions."""
from collections import Counter
from types import SimpleNamespace
import unittest

from duelframe.shadow import continuation
from duelframe.shadow.base import DECK, GRAVE, HAND
from duelframe.shadow.rules import Rules


def shown(p, zone, card):
    slot = p | zone << 1
    return [["CardMove", 11 << 16, p | DECK << 1, slot, 0],
            ["CardSet", p, zone, 0, 0],
            ["CardFlipTurn", slot | 1 << 14, 1, 4, card],
            ["CardLockon", p, zone, 2, card],
            ["CardFlipTurn", slot, 0, 4, 0]]


class Engine:
    def __init__(self, mix, p):
        self.mix = mix
        self.counts = {(p,DECK): 3, (p,10): 1, (p,7): 0, (1-p,HAND): 3, (p,GRAVE): 2}
        self.faces = {(p,2,0): 1, (p,10,0): 0}

    def __call__(self, name, *args):
        return {"DuelGetCardNum": self.counts, "DuelGetCardFace": self.faces}[name][args]

    def dialog(self):
        return dict(mix=self.mix)


class Continuation(unittest.TestCase):
    def scene(self, kind, p=0):
        s = Rules()
        s.him, s.me, s.next, s.stats = p, 1-p, 1, Counter()
        s.waiting = ("RunDialog", 3, 1, 68, p)
        self.mix = [[1, kind], [5, 821]]
        s.e = Engine(self.mix, p)
        s.whose = lambda n: 0
        s.uid = lambda r,z,i: {(p, 2, 0): 68, (p,10,0): 4, (p,GRAVE,0): 12,
                               (p,GRAVE,1): 16, (1-p,HAND,0): 3, (1-p,HAND,1): 5, (1-p,HAND,2): 7}.get((r,z,i), 0)
        s.pile = lambda r,z: [3,5,7] if (r,z) == (1-p,HAND) else [12,16] if (r,z) == (p,GRAVE) else []
        s.card = lambda uid: {68: 821, 4: 302, 3: 33, 5: 55, 7: 77, 12: 303, 16: 304}.get(uid)
        self.link = dict(player=p, uid=68, zone=2, number=2, card=821, state=1)
        note = dict(text=54 if kind == 38 else 58, mix=[])
        s.public = SimpleNamespace(resolving=2, chain=[dict(number=1, state=0), self.link],
                                   locked=[], activating=None, said=note)
        s.want = [["ChainRun", p*257, 2, 2, 821], ["ChainStep", p*257, 2, 0, 821]]
        s.uids = [68,0]
        board = dict(my_player=1-p, counts=[[0]*19 for _ in range(2)],
                     cards=[dict(player=1-p, locate=HAND, index=i, card_id=x) for i,x in enumerate((33,77))])
        board["counts"][1-p][HAND] = 2
        if kind == 38:
            s.want += shown(p,10,302) + shown(p,7,119)
            s.want += [["MonstShuffle", p, 1 << 10 | 1 << 7, 0, 0], ["DeckShuffle", p, 0, 0, 0],
                       ["ChainEnd", p*257, 2, 2, 821]]
            s.uids += [4,0,0,4,0]
            s.cursor = 7
        else:
            me = 1-p
            s.want += [["CardMove", 0, p | HAND << 1, p | GRAVE << 1 | 1 << 14, 303],
                      ["CardMove", 0, p | DECK << 1, p | GRAVE << 1 | 1 << 14 | 1 << 6, 304],
                      ["DeckShuffle", p, 0, 0, 0],
                      ["CardLockon", me, HAND | 1 << 8, 1, 0],
                      ["CardMove", 0, me | HAND << 1 | 1 << 6, me | DECK << 1, 55],
                      ["DeckShuffle", me, 0, 0, 0],
                      ["ChainEnd", p*257, 2, 2, 821]]
            s.cursor = 5
            s.uids += [12,16,0]
        s.asked = [dict(end=0), dict(end=len(s.want), said=[dict(frame=dict(board=board))])]
        return s

    def test_only_the_proven_answer_is_offered_in_both_seats(self):
        for player in (0,1):
            for kind in (38,122):
                s = self.scene(kind, player)
                self.assertEqual(s.ways(), [[("DuelDlgSetResult", 1)]])
                self.assertEqual(s.stats["continuation confirmed by public resolution"], 1)

    def test_instance_link_and_visible_interval_are_required(self):
        for kind in (38,122):
            for key, bad in (("player",1), ("uid",70), ("zone",4), ("state",2), ("card",304), ("number",1)):
                s = self.scene(kind)
                self.link[key] = bad
                self.assertFalse(continuation.confirmed(s,68,self.mix))
            s = self.scene(kind)
            self.assertFalse(continuation.confirmed(s,70,self.mix))
            self.assertFalse(continuation.confirmed(s,68,[[1,kind],[5,99]]))
            self.assertFalse(continuation.confirmed(s,68,[[1,kind]]))
            s.asked[0]["end"] = 1
            self.assertFalse(continuation.confirmed(s,68,self.mix))
            s.asked[0]["end"] = 0
            s.asked[1]["end"] -= 1
            self.assertFalse(continuation.confirmed(s,68,self.mix))
            s = self.scene(kind)
            s.uid = lambda *args: 70
            self.assertFalse(continuation.confirmed(s,68,self.mix))
            s = self.scene(kind)
            s.public.said = None
            self.assertFalse(continuation.confirmed(s,68,self.mix))

    def test_different_slots_are_required_even_for_a_matching_print(self):
        s = self.scene(38)
        s.want[7:12] = shown(0,7,302)
        self.assertTrue(continuation.confirmed(s,68,self.mix))
        s.want[7:12] = shown(0,10,302)
        self.assertFalse(continuation.confirmed(s,68,self.mix))
        s.want[7:12] = shown(0,12,302)
        self.assertFalse(continuation.confirmed(s,68,self.mix))
        s.want[7:12] = shown(1,7,302)
        self.assertFalse(continuation.confirmed(s,68,self.mix))

    def test_missing_or_unrelated_callbacks_do_not_force_a_response(self):
        for kind, length in ((38,15),(122,9)):
            for i in range(length):
                s = self.scene(kind)
                s.want[i][0] = "TurnChange"
                self.assertFalse(continuation.confirmed(s,68,self.mix))
        s = self.scene(122)
        s.want[6][4] = 0
        self.assertFalse(continuation.confirmed(s,68,self.mix))
        s.want[6][4] = 44
        self.assertFalse(continuation.confirmed(s,68,self.mix))
        s.want[6][4] = 55
        s.want[5][2] = HAND
        self.assertFalse(continuation.confirmed(s,68,self.mix))

    def test_conflicting_actors_or_a_changed_board_do_not_prove_a_choice(self):
        for kind in (38,122):
            for change in (lambda s: s.public.chain[0].update(state=1),
                           lambda s: s.e.faces.update({(0,2,0): 0}),
                           lambda s: setattr(s.public, "locked", [dict(uid=68)]),
                           lambda s: setattr(s.public, "activating", dict(uid=68)),
                           lambda s: s.uids.__setitem__(0,13)):
                s = self.scene(kind)
                change(s)
                self.assertFalse(continuation.confirmed(s,68,self.mix))
        for change in (lambda s: s.uids.__setitem__(5,8),
                       lambda s: s.uids.__setitem__(2,7),
                       lambda s: s.e.counts.update({(0,10): 0}),
                       lambda s: s.e.counts.update({(0,7): 1}),
                       lambda s: s.e.counts.update({(0,DECK): 0}),
                       lambda s: s.e.faces.update({(0,10,0): 1}),
                       lambda s: s.want[12].__setitem__(2,0)):
            s = self.scene(38)
            change(s)
            self.assertFalse(continuation.confirmed(s,68,self.mix))

    def test_payments_are_the_two_public_grave_arrivals(self):
        for pair in ([12,12], [16,12], [68,16], [12,0]):
            s = self.scene(122)
            s.uids[2:4] = pair
            self.assertFalse(continuation.confirmed(s,68,self.mix))
        s = self.scene(122)
        s.want[2][3] += 64
        s.want[3][3] += 64
        self.assertFalse(continuation.confirmed(s,68,self.mix))
        s = self.scene(122)
        s.want[2][4] = 304
        self.assertFalse(continuation.confirmed(s,68,self.mix))
        s = self.scene(122)
        s.e.counts[0,GRAVE] = 3
        self.assertFalse(continuation.confirmed(s,68,self.mix))

    def test_two_public_payments_from_deck_require_both_arrivals(self):
        for p in (0,1):
            s = self.scene(122,p)
            s.want[2][2] = p | DECK << 1
            self.assertEqual(s.ways(), [[("DuelDlgSetResult", 1)]])
            s.uids[2] = s.uids[3]
            self.assertFalse(continuation.confirmed(s,68,self.mix))
            for source in ((1-p) | DECK << 1, p | DECK << 1 | 1 << 6,
                           p | HAND << 1 | 1 << 14, p | GRAVE << 1):
                s = self.scene(122,p)
                s.want[2][2] = source
                self.assertFalse(continuation.confirmed(s,68,self.mix))
            s = self.scene(122,p)
            s.want[3][2] = p | HAND << 1
            self.assertFalse(continuation.confirmed(s,68,self.mix))

    def test_known_hand_must_match_the_ordered_survivors(self):
        s = self.scene(122)
        board = s.asked[1]["said"][0]["frame"]["board"]
        board["cards"][1]["card_id"] = 33
        self.assertFalse(continuation.confirmed(s,68,self.mix))
        board["cards"][1]["card_id"] = 77
        board["counts"][1][HAND] = 3
        self.assertFalse(continuation.confirmed(s,68,self.mix))
        board["counts"][1][HAND] = 2
        s.want.append(["HandShuffle",1,0,0,0])
        s.asked[1]["end"] += 1
        self.assertFalse(continuation.confirmed(s,68,self.mix))

    def test_unrelated_question_is_not_pinned(self):
        for kind in (38,122):
            s = self.scene(kind)
            s.public.chain[0]["state"] = 1
            s.shown_draw_slot = lambda: None
            s.own_activation_cost = lambda *args: None
            self.assertEqual(len(s.ways()), 2)
            self.assertFalse(s.stats)
